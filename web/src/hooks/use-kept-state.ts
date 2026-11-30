/**
 * A state that outlives its page: a React state, copied into the query cache under `key` at each
 * change, that starts from that copy when the page comes back (the onboarding's first step, left
 * by the browser's back and opened again). The copy goes at sign-out with the rest of the cache,
 * or with `forgetKeptState`. The state itself stays local, so typing in a field is never delayed.
 */
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

export function useKeptState<T>(key: readonly string[], initial: T): [T, (update: T | ((current: T) => T)) => void] {
  const queryClient = useQueryClient();
  const [value, setValue] = useState<T>(() => queryClient.getQueryData<T>(key) ?? initial);
  useEffect(() => {
    // No page observes the copy: without this, the cache would drop it after a few minutes.
    queryClient.setQueryDefaults(key, { gcTime: Infinity });
    queryClient.setQueryData(key, value);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the key never changes for a page
  }, [queryClient, value]);
  return [value, setValue];
}

/** Forgets every state kept under keys that start with `prefix`. */
export function forgetKeptState(queryClient: QueryClient, prefix: readonly string[]): void {
  queryClient.removeQueries({ queryKey: prefix });
}
