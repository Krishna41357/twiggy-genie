import { type FormEvent, useState } from "react";

import { api, session } from "../api";
import { EMPTY_PROFILE, ProfileFields, toRequest } from "./ProfileFields";

export function Welcome() {
  const [isNew, setIsNew] = useState(true);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [profile, setProfile] = useState(EMPTY_PROFILE);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem("");
    try {
      const body = isNew ? { email, password, profile: toRequest(profile) } : { email, password };
      const { token } = await api<{ token: string }>(`/auth/${isNew ? "signup" : "login"}`, "POST", body);
      session.token = token;
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(0,36rem)]">
      <section className="flex flex-col justify-between gap-10 bg-leaf px-6 py-8 text-white sm:px-12 lg:py-12">
        <p className="font-display text-2xl font-bold">Twiggy</p>
        <div className="max-w-xl">
          <h1 className="text-4xl font-bold sm:text-6xl">Say what you're craving. Genie orders it.</h1>
          <blockquote className="mt-8 w-fit max-w-md rounded-2xl rounded-bl-sm bg-white px-5 py-3 text-ink">
            Something spicy under ₹300 in 30 minutes. No peanuts, I'm vegetarian.
          </blockquote>
          <p className="mt-6 max-w-md text-lg">
            Genie skips dishes that clash with your diet or allergies, and never places an order
            until you say yes.
          </p>
        </div>
        <p className="text-white/80">Bengaluru, Chennai, Delhi, Hyderabad, Mumbai and Pune</p>
      </section>

      <form onSubmit={submit} className="flex flex-col justify-center gap-4 px-6 py-10 sm:px-12">
        <h2 className="text-3xl font-bold">{isNew ? "Create your account" : "Log in"}</h2>
        <label className="font-semibold">
          Email
          <input
            className="field mt-1 font-normal"
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label className="font-semibold">
          Password
          <input
            className="field mt-1 font-normal"
            type="password"
            required
            minLength={isNew ? 8 : undefined}
            autoComplete={isNew ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {isNew && <span className="text-sm font-normal text-soft">At least 8 characters</span>}
        </label>
        {isNew && <ProfileFields value={profile} onChange={setProfile} />}
        {problem && (
          <p role="alert" className="font-semibold text-chilli">
            {problem}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <button className="primary" disabled={busy}>
            {isNew ? "Create account" : "Log in"}
          </button>
          <button type="button" className="quiet" onClick={() => setIsNew(!isNew)}>
            {isNew ? "I have an account" : "I'm new here"}
          </button>
        </div>
      </form>
    </main>
  );
}
