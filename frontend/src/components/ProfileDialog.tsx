import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { api } from "../api";
import type { Profile } from "../types";
import { ProfileFields, toRequest } from "./ProfileFields";

export function ProfileDialog({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const queryClient = useQueryClient();
  const { data: saved } = useQuery({ queryKey: ["profile"], queryFn: () => api<Profile>("/me/profile") });
  const [draft, setDraft] = useState<Profile>();
  const save = useMutation({
    mutationFn: (profile: Profile) => api<Profile>("/me/profile", "PUT", toRequest(profile, saved)),
    onSuccess: (profile) => {
      queryClient.setQueryData(["profile"], profile);
      queryClient.invalidateQueries({ queryKey: ["cart"] });
      queryClient.invalidateQueries({ queryKey: ["usuals"] });
      queryClient.invalidateQueries({ queryKey: ["open-restaurants"] });
      queryClient.invalidateQueries({ queryKey: ["suggestions"] });
      onClose();
    },
  });

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const profile = draft ?? saved;
  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      className="m-auto w-full max-w-xl rounded-xl bg-steel p-6 text-ink backdrop:bg-ink/60"
      aria-labelledby="profile-title"
    >
      <h2 id="profile-title" className="mb-4 text-2xl font-bold">
        Profile
      </h2>
      {profile && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(profile);
          }}
        >
          <ProfileFields value={profile} onChange={setDraft} />
          {save.error && <p className="mt-3 font-semibold text-chilli">{save.error.message}</p>}
          <div className="mt-5 flex gap-2">
            <button className="primary" disabled={save.isPending}>
              Save profile
            </button>
            <button type="button" className="quiet" onClick={onClose}>
              Close
            </button>
          </div>
        </form>
      )}
    </dialog>
  );
}
