'use client';

import { useRef, useState } from 'react';
import type { DownReason, Vote } from '../lib/api';

export type Reaction = {
  vote: Vote | null;
  reason: DownReason | null;
};

type Outcome = 'saved' | 'rejected' | 'unknown';

const TIMEOUT = 10_000;
const unfinished = new Set<Promise<boolean>>();

export const settleReactions = async (): Promise<boolean> => {
  let areSaved = true;
  while (unfinished.size > 0) {
    const results = await Promise.all(unfinished);
    areSaved = areSaved && results.every(Boolean);
  }
  return areSaved;
};

const isSame = (one: Reaction, other: Reaction): boolean => one.vote === other.vote && one.reason === other.reason;

const save = async (id: number, reaction: Reaction): Promise<Outcome> => {
  const change = reaction.vote
    ? { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify(reaction) }
    : { method: 'DELETE' };
  try {
    const response = await fetch(`/api/articles/${id}/reaction`, {
      ...change,
      keepalive: true,
      signal: AbortSignal.timeout(TIMEOUT),
    });
    return response.ok ? 'saved' : 'rejected';
  } catch {
    return 'unknown';
  }
};

export const useReaction = (id: number, initial: Reaction) => {
  const [shown, setShown] = useState(initial);
  const [hasFailed, setHasFailed] = useState(false);
  const progress = useRef({
    wanted: initial,
    confirmed: initial,
    isCertain: true,
    isSaving: false,
  });

  const apply = async (next: Reaction): Promise<boolean> => {
    const state = progress.current;
    state.wanted = next;
    setShown(next);
    setHasFailed(false);
    if (state.isSaving) return true;
    state.isSaving = true;
    let isSaved = true;
    while (!state.isCertain || !isSame(state.wanted, state.confirmed)) {
      const target = state.wanted;
      const outcome = await save(id, target);
      if (outcome === 'saved') {
        state.confirmed = target;
        state.isCertain = true;
        isSaved = true;
        continue;
      }
      if (outcome === 'unknown') state.isCertain = false;
      isSaved = false;
      if (state.wanted !== target) continue;
      if (target === state.confirmed) break;
      state.wanted = state.confirmed;
      setShown(state.confirmed);
      setHasFailed(true);
    }
    state.isSaving = false;
    return isSaved;
  };

  const change = (next: Reaction) => {
    const work = apply(next);
    unfinished.add(work);
    void work.finally(() => unfinished.delete(work));
  };

  return { shown, hasFailed, change };
};
