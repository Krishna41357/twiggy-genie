"""Genie's graph.

    START -> route -+-> think <-> act -> preview -> END      (the user must reply)
                    |     |        +--> END                  (asked a question, or whether to cancel)
                    |     +-----------> END                  (answered)
                    +-> place ----------> END                (the user said yes)
                    +-> cancel ---------> END                (the user said yes to cancelling)
                    +-> ask_cancel -----> END                (the Cancel order button was pressed)
                    +-> raise_limit ----> END                (the user agreed to spend more)
                    +-> decline --------> END                (the user said no)

`think` is the only node that calls the model, and the model isn't offered place_order. Only the
`place` node calls it, and only `route` leads there, when a preview is waiting and the new message
is a plain yes. The model may ask for cancel_order, but `act` turns that into a question to the user,
and only the `cancel` node carries it out.
"""

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command

from app.agent.hindi import respell
from app.agent.limits import WHOLE_ORDER, read_limit
from app.agent.prompt import (
    GROUP_HELP,
    GROUP_WORDS,
    SYSTEM,
    cancel_text,
    high_value_text,
    over_limit_text,
    placed_text,
    preview_text,
    situation,
)
from app.agent.replies import Reply, read_reply
from app.agent.tools import ToolOutcome, TwiggyTools
from app.enums import ErrorCode
from app.schemas import OrderOut, ProfileOut, UsualOut

MAX_ROUNDS = 8  # model calls per message
MAX_SEARCHES = 3  # per message
SEARCHED_ENOUGH = (
    "Not run. That's enough searching for one message. Tell the user what you found, or what is "
    "blocking it, such as an allergy, the price limit or closed restaurants."
)
KEEP_RESULTS_FOR_TURNS = 2  # older tool results are dropped from what the model reads

ASK_USER = {
    "type": "function",
    "function": {
        "name": "ask_user",
        "description": "Ask the user one short question and wait. Use only when you can't act.",
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 4,
                    "description": "Short answers the user can tap",
                },
            },
            "required": ["question"],
        },
    },
}


# What the app sends for its Cancel order button. Code handles it, because the user has only seconds
# left to cancel and the order is already known.
CANCEL_BUTTON = re.compile(r"Cancel my order (ord_[\w-]+)")


# Offered only as the first step after a message, when an older limit may no longer apply. The model
# judges the meaning; code decides what happens to the limit.
NEW_REQUEST = {
    "type": "function",
    "function": {
        "name": "start_new_request",
        "description": "The user now wants a different food from the one their price limit was for. "
        "Not for another option, a swap or a change to the same request.",
        "parameters": {"type": "object", "properties": {}},
    },
}


class GenieState(MessagesState):
    # What a yes would do. stage is "preview" or "high_value" (with confirmation_id and total),
    # "limit" (with the preview that costs more than the user's limit), or "cancel" (with order_id).
    pending: dict[str, Any] | None
    profile_budget: int  # the usual budget, refreshed from the profile on every message
    chat_limit: int | None  # what the user said in this chat, such as "under 150"; it wins
    whole_order: bool  # the limit covers the whole order, so a new request doesn't drop it
    before_limit: list[str]  # dishes already in the cart when it was said, so it isn't about them
    old_limit: int | None  # dropped by a new request, kept to remind the user
    asked: bool  # the last reply was a question, so this turn must act
    rounds: int
    cart: dict[str, Any]  # as of the last tool call this turn


@dataclass
class Context:
    """What one turn needs. Rebuilt per request and never saved."""

    model: BaseChatModel
    tools: TwiggyTools
    profile: ProfileOut
    history: list[OrderOut]
    usuals: list[UsualOut]


Run = Runtime[Context]


# ---------- Helpers ----------


def say(text: str, **card: Any) -> AIMessage:
    """A reply written by code, not by the model. `card` tells the app what to draw."""
    get_stream_writer()({"type": "message", "text": text, "card": card or None})
    return AIMessage(content=text, additional_kwargs={"card": card} if card else {})


def not_run(call: dict[str, Any], text: str = "Not run. Waiting for the user.") -> ToolMessage:
    """Answer a request without running a tool. Providers reject calls left unanswered."""
    return ToolMessage(text, tool_call_id=call["id"], name=call["name"], artifact={"hidden": True})


async def use_tool(
    run: Run, name: str, arguments: dict[str, Any], call_id: str
) -> tuple[ToolOutcome, ToolMessage]:
    """Call one MCP tool, streaming its start, its end and any new cart to the app."""
    emit = get_stream_writer()
    emit({"type": "tool_start", "id": call_id, "name": name, "arguments": arguments})
    outcome = await run.context.tools.call(name, arguments)
    error = outcome.data.get("error") or {}
    trace = {"ok": outcome.ok, "code": outcome.code, "ms": outcome.ms, "note": error.get("message")}
    emit({"type": "tool_end", "id": call_id, **trace})
    if outcome.ok and name in {"add_to_cart", "update_cart_item", "view_cart"}:
        emit({"type": "cart", "cart": outcome.data})
    message = ToolMessage(outcome.for_model(), tool_call_id=call_id, name=name, artifact=trace)
    return outcome, message


async def use_tool_from_code(
    run: Run, name: str, arguments: dict[str, Any]
) -> tuple[ToolOutcome, list[AnyMessage]]:
    """Like use_tool, plus the matching request, so the saved history stays well formed."""
    call_id = f"call_{uuid.uuid4().hex[:16]}"
    request = AIMessage(content="", tool_calls=[{"name": name, "args": arguments, "id": call_id}])
    outcome, message = await use_tool(run, name, arguments, call_id)
    return outcome, [request, message]


def offered_tools(run: Run, cart: dict[str, Any]) -> list[dict[str, Any]]:
    """Only the tools that have something to work on.

    Decided from the cart and the orders, never from the message, so no wording can bring one back.
    """
    hidden = set()
    if not cart.get("items"):
        hidden.add("update_cart_item")
    if not run.context.history:
        hidden |= {"track_order", "cancel_order"}
    return [d for d in run.context.tools.definitions if d["function"]["name"] not in hidden]


def searches_this_turn(messages: list[AnyMessage]) -> int:
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    asked = [c["name"] for m in messages[start:] if isinstance(m, AIMessage) for c in m.tool_calls]
    return asked.count("search_restaurants")


def limited_items(cart: dict[str, Any], state: GenieState) -> list[dict[str, Any]]:
    """The lines a chat limit is about: what was added since, or everything if nothing was."""
    before = state.get("before_limit") or []
    everyone = state.get("whole_order")
    return [
        i
        for i in cart["items"]
        if i["dish_id"] not in before and (everyone or not i.get("added_by"))
    ] or cart["items"]


def limit_may_be_old(state: GenieState) -> bool:
    said = next(m.text for m in reversed(state["messages"]) if isinstance(m, HumanMessage))
    has_item_limit = state.get("chat_limit") is not None and not state.get("whole_order")
    return has_item_limit and read_limit(said) is None


def show_preview(preview: dict[str, Any], state: GenieState) -> dict[str, Any]:
    """Present the preview word for word from the server's data, and remember what is waiting.

    Over the limit stated in chat, ask about that first, so a quick yes can't overspend. Over only the
    profile's budget, the preview carries the server's warning instead.
    """
    total = preview["cart"]["total"]
    limit, old_limit = state.get("chat_limit"), state.get("old_limit")
    items = limited_items(preview["cart"], state)
    if limit is not None and sum(i["line_total"] for i in items) > limit:
        question = say(over_limit_text(items, limit), kind="question", options=["Yes", "No"])
        return {"messages": [question], "pending": {"stage": "limit", "preview": preview}}
    if old_limit is not None and total > old_limit:
        reminder = f"You mentioned a ₹{old_limit:,} limit earlier, for a different request."
        preview = preview | {"warnings": [*preview["warnings"], reminder]}
    return {
        "messages": [say(preview_text(preview), kind="preview", preview=preview)],
        "pending": {
            "confirmation_id": preview["confirmation_id"],
            "total": total,
            "stage": "preview",
        },
    }


def show_cancel(order: dict[str, Any]) -> dict[str, Any]:
    return {
        "messages": [say(cancel_text(order), kind="cancel", order=order)],
        "pending": {"stage": "cancel", "order_id": order["order_id"]},
    }


def for_model(messages: list[AnyMessage]) -> list[AnyMessage]:
    """The conversation without stale tool results, which are most of its tokens."""
    turns = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    cutoff = turns[-KEEP_RESULTS_FOR_TURNS] if len(turns) >= KEEP_RESULTS_FOR_TURNS else 0
    return [
        m.model_copy(update={"content": "[old result; call the tool again if needed]"})
        if isinstance(m, ToolMessage) and i < cutoff
        else m
        for i, m in enumerate(messages)
    ]


def new_limit(text: str, state: GenieState) -> dict[str, Any]:
    if read_limit(text) is None:
        return {"chat_limit": read_limit(text, state.get("chat_limit"))}
    whole_order = bool(WHOLE_ORDER.search(respell(text)))
    return {"chat_limit": read_limit(text), "whole_order": whole_order, "old_limit": None}


# ---------- Nodes ----------


async def route(
    state: GenieState,
) -> Command[Literal["think", "place", "cancel", "ask_cancel", "raise_limit", "decline"]]:
    text = state["messages"][-1].text
    if CANCEL_BUTTON.fullmatch(text):
        return Command(goto="ask_cancel")
    if pending := state.get("pending"):
        stage = pending["stage"]
        reply = read_reply(text, cancelling=stage == "cancel")
        if reply is Reply.YES:
            return Command(goto={"cancel": "cancel", "limit": "raise_limit"}.get(stage, "place"))
        if reply is Reply.NO:
            return Command(goto="decline")
    # Anything else drops what was waiting, so a later "yes" can't approve something old.
    return Command(
        goto="think",
        update={"pending": None, "rounds": 0} | new_limit(text, state),
    )


async def think(state: GenieState, runtime: Run) -> Command[Literal["act", "__end__"]]:
    context = runtime.context
    emit = get_stream_writer()
    cart = state.get("cart") or {}
    before = {}
    if state["rounds"] == 0:  # it may have changed in the app since the last message
        cart = (await context.tools.call("view_cart", {})).data
        emit({"type": "cart", "cart": cart})
        if read_limit(state["messages"][-1].text) is not None:
            in_cart = [i["dish_id"] for i in cart.get("items", [])]
            before = {"before_limit": [] if state["whole_order"] else in_cart}
    facts = situation(
        context.profile, cart, context.history, context.usuals, state.get("chat_limit")
    )
    system = f"{SYSTEM}\n\n{facts}"
    said = next(m.text for m in reversed(state["messages"]) if isinstance(m, HumanMessage))
    if GROUP_WORDS.search(said):
        system += f"\n{GROUP_HELP}"

    definitions = offered_tools(runtime, cart)
    if state.get("asked"):
        system += "\nYou just asked a question. Don't ask another. Pick a good default and say so."
    else:
        definitions.append(ASK_USER)
    if state["rounds"] == 0 and limit_may_be_old(state):
        definitions.append(NEW_REQUEST)
        system += "\nThe limit is from an earlier message. If this one asks for a different food, "
        system += "call start_new_request first."
    model: Any = context.model
    if state["rounds"] < MAX_ROUNDS:
        model = model.bind_tools(definitions)
    else:
        system += "\nYou are out of tool calls. Tell the user where things stand."

    reply = None
    async for chunk in model.astream([SystemMessage(system), *for_model(state["messages"])]):
        if chunk.text:
            emit({"type": "token", "text": chunk.text})
        reply = chunk if reply is None else reply + chunk
    message = AIMessage(
        content=reply.text,
        tool_calls=reply.tool_calls,
        invalid_tool_calls=reply.invalid_tool_calls,
        usage_metadata=reply.usage_metadata,
        id=reply.id,
    )
    if reply.usage_metadata:
        emit(
            {
                "type": "usage",
                **{k: reply.usage_metadata[k] for k in ("input_tokens", "output_tokens")},
            }
        )
    update = {"messages": [message], "rounds": state["rounds"] + 1, "cart": cart} | before
    if message.tool_calls:
        return Command(goto="act", update=update)
    if not message.content:
        update["messages"] = [say("Sorry, I lost my train of thought. Could you say that again?")]
    return Command(goto=END, update=update | {"asked": False})


async def act(state: GenieState, runtime: Run) -> Command[Literal["think", "__end__"]]:
    calls = state["messages"][-1].tool_calls
    results: list[AnyMessage] = []
    preview = None
    to_cancel = None
    cart = state["cart"]
    limits: dict[str, Any] = {}
    searches = searches_this_turn(state["messages"][:-1])

    question = next((c for c in calls if c["name"] == "ask_user"), None)
    if question and not state.get("asked"):
        # Asking means waiting, so anything else requested alongside is not run.
        results = [not_run(call) for call in calls]
        text = question["args"].get("question") or "What would you like to eat?"
        options = question["args"].get("options") or []
        results.append(say(text, kind="question", options=options[:4]))
        return Command(goto=END, update={"messages": results, "asked": True})

    for call in calls:  # in order: a preview must see the adds before it
        if call["name"] == "start_new_request" and state["rounds"] == 1 and limit_may_be_old(state):
            limits = {"chat_limit": None, "old_limit": state["chat_limit"]}
            results.append(not_run(call, "Done. The earlier price limit no longer applies."))
            continue
        if call["name"] == "search_restaurants":
            searches += 1
            if searches > MAX_SEARCHES:
                results.append(not_run(call, SEARCHED_ENOUGH))
                continue
        if call["name"] not in {d["function"]["name"] for d in offered_tools(runtime, cart)}:
            results.append(
                ToolMessage(
                    json.dumps({"error": {"code": "NOT_ALLOWED", "message": "Not available now."}}),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
            )
            continue
        if call["name"] == "cancel_order" and to_cancel is None:
            # Look the order up first: a question only makes sense if this user can cancel it.
            order_id = {"order_id": str(call["args"].get("order_id", ""))}
            lookup = f"{call['id']}_lookup"  # its own step in the trace
            outcome, message = await use_tool(runtime, "track_order", order_id, lookup)
            if outcome.ok and outcome.data["can_cancel"]:
                to_cancel = outcome.data
                message = not_run(call)
            elif outcome.ok:  # too late: let the server's own refusal say so
                _, message = await use_tool(runtime, "cancel_order", order_id, call["id"])
            else:
                message.tool_call_id = call["id"]
            results.append(message)
            continue
        if call["name"] == "cancel_order":
            results.append(not_run(call))  # one question at a time
            continue
        outcome, message = await use_tool(runtime, call["name"], call["args"], call["id"])
        results.append(message)
        if call["name"] == "preview_order":
            preview = outcome.data if outcome.ok else None
        elif call["name"] in {"add_to_cart", "update_cart_item"}:
            preview = None  # the cart moved on after that preview
            cart = outcome.data if outcome.ok else cart
    if to_cancel:
        shown = show_cancel(to_cancel)
        shown["messages"] = results + shown["messages"]
        return Command(goto=END, update=shown | limits | {"cart": cart, "asked": False})
    if preview is None:
        return Command(goto="think", update={"messages": results, "cart": cart} | limits)
    shown = show_preview(preview, state | limits)
    shown["messages"] = results + shown["messages"]
    return Command(goto=END, update=shown | limits | {"asked": False})


async def place(state: GenieState, runtime: Run) -> dict[str, Any]:
    pending = state["pending"]
    arguments = {"confirmation_id": pending["confirmation_id"]}
    if pending["stage"] == "high_value":
        arguments["confirm_high_value"] = True
    outcome, messages = await use_tool_from_code(runtime, "place_order", arguments)
    if outcome.ok:
        get_stream_writer()(
            {"type": "cart", "cart": (await runtime.context.tools.call("view_cart", {})).data}
        )
        reply = say(placed_text(outcome.data), kind="order", order=outcome.data)
        return {
            "messages": [*messages, reply],
            "pending": None,
            "chat_limit": None,
            "old_limit": None,
        }
    if outcome.code == ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED:
        reply = say(high_value_text(pending["total"]), kind="high_value", total=pending["total"])
        return {"messages": [*messages, reply], "pending": pending | {"stage": "high_value"}}
    if outcome.code in {ErrorCode.CONFIRMATION_EXPIRED, ErrorCode.CART_CHANGED}:
        # That yes was for something else. Show the current cart and wait for a new one.
        again, more = await use_tool_from_code(runtime, "preview_order", {})
        messages += more
        if again.ok:
            why = "took too long" if outcome.code == ErrorCode.CONFIRMATION_EXPIRED else "changed"
            messages.append(say(f"That preview {why}, so I haven't ordered. Here it is again."))
            shown = show_preview(again.data, state)
            return shown | {"messages": messages + shown["messages"]}
        outcome = again
    reply = say(f"I couldn't place that. {outcome.data['error']['message']}")
    return {"messages": [*messages, reply], "pending": None}


async def ask_cancel(state: GenieState, runtime: Run) -> dict[str, Any]:
    [order_id] = CANCEL_BUTTON.fullmatch(state["messages"][-1].text).groups()
    outcome, messages = await use_tool_from_code(runtime, "track_order", {"order_id": order_id})
    if outcome.ok and outcome.data["can_cancel"]:
        shown = show_cancel(outcome.data)
        return shown | {"messages": messages + shown["messages"], "asked": False}
    if outcome.ok:
        text = "It's too late to cancel. The kitchen has already started on this order."
        if outcome.data["status"] == "CANCELLED":
            text = "This order is already cancelled."
    else:
        text = f"I couldn't check that order. {outcome.data['error']['message']}"
    return {"messages": [*messages, say(text)], "pending": None, "asked": False}


async def cancel(state: GenieState, runtime: Run) -> dict[str, Any]:
    order_id = {"order_id": state["pending"]["order_id"]}
    outcome, messages = await use_tool_from_code(runtime, "cancel_order", order_id)
    if outcome.ok:
        text = f"Cancelled. Your order from {outcome.data['restaurant_name']} won't be made."
    else:  # the kitchen may have started while the question was on screen
        text = f"I couldn't cancel it. {outcome.data['error']['message']}"
    return {"messages": [*messages, say(text)], "pending": None}


async def raise_limit(state: GenieState) -> dict[str, Any]:
    """The yes was for the higher limit only. Placing the order needs its own yes."""
    preview = state["pending"]["preview"]
    raised = {"chat_limit": sum(i["line_total"] for i in limited_items(preview["cart"], state))}
    return show_preview(preview, state | raised) | raised


async def decline(state: GenieState) -> dict[str, Any]:
    if state["pending"]["stage"] == "cancel":
        return {"messages": [say("Okay, your order is still on.")], "pending": None}
    text = "Okay, I haven't ordered anything. Your cart is still here if you want to change it."
    return {"messages": [say(text)], "pending": None}


def build_graph(checkpointer: Any) -> Any:
    graph = StateGraph(GenieState, context_schema=Context)
    graph.add_node("route", route)
    graph.add_node("think", think)
    graph.add_node("act", act)
    graph.add_node("place", place)
    graph.add_node("cancel", cancel)
    graph.add_node("ask_cancel", ask_cancel)
    graph.add_node("raise_limit", raise_limit)
    graph.add_node("decline", decline)
    graph.add_edge(START, "route")
    graph.add_edge("place", END)
    graph.add_edge("cancel", END)
    graph.add_edge("ask_cancel", END)
    graph.add_edge("raise_limit", END)
    graph.add_edge("decline", END)
    return graph.compile(checkpointer=checkpointer)
