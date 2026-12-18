/**
 * The inbox's search, from the list's toolbar: a Search button after the lowest score (after
 * Filters on the other tabs), which turns green and opens a field on a row of its own under the
 * toolbar; clicked again, it closes the field and clears the search, so no search stays on out of
 * sight. The list follows each key typed: the API keeps the offers of the tab holding every word,
 * each at the start of a word, case and accents ignored (`GET /offers`, `search`), and the tabs'
 * counts follow. The page keeps the words in the address.
 */
import { Search, X } from "lucide-react";
import type { RefObject } from "react";

import { messages } from "@/messages";
import { MAX_SEARCH_CHARS } from "@/lib/caps";
import { cn } from "@/lib/utils";
import { SEARCH_ICON_ONLY_BELOW, SEARCH_ICON_ONLY_PADDING } from "@/pages/offers/toolbar-widths";

export const SEARCH_FIELD_ID = "offer-search";

export function SearchToggle({
  open,
  onToggle,
  buttonRef,
}: {
  open: boolean;
  onToggle: () => void;
  buttonRef: RefObject<HTMLButtonElement | null>;
}) {
  return (
    <button
      ref={buttonRef}
      type="button"
      aria-expanded={open}
      aria-controls={open ? SEARCH_FIELD_ID : undefined}
      onClick={onToggle}
      className={cn(
        "inline-flex h-11 shrink-0 items-center gap-2 rounded-full px-4 font-semibold whitespace-nowrap transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
        SEARCH_ICON_ONLY_PADDING,
        open ? "bg-primary text-primary-foreground hover:bg-primary-hover" : "bg-card hover:bg-accent",
      )}
    >
      <Search aria-hidden className="size-4" />
      <span className={SEARCH_ICON_ONLY_BELOW}>{messages.offers.search.button}</span>
    </button>
  );
}

/**
 * The field under the toolbar. Escape clears it, then closes it (`onClose`); its ✕ clears it and
 * keeps the focus in it. `focusOnOpen` is true when the user opened it, not when a reload or a
 * link opens it with words already searched; `inputRef` lets the page put the focus back in it.
 */
export function SearchField({
  value,
  placeholder,
  focusOnOpen,
  inputRef: input,
  onChange,
  onClose,
}: {
  value: string;
  placeholder: string;
  focusOnOpen: boolean;
  inputRef: RefObject<HTMLInputElement | null>;
  onChange: (value: string) => void;
  onClose: () => void;
}) {
  const text = messages.offers.search;
  return (
    <div className="mb-2 flex h-11 items-center gap-2 rounded-full bg-card pr-1.5 pl-4 focus-within:ring-3 focus-within:ring-ring/50">
      <Search aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      <input
        ref={input}
        id={SEARCH_FIELD_ID}
        type="search"
        // Opened by the user's click, the field is where they type next.
        autoFocus={focusOnOpen}
        autoComplete="off"
        enterKeyHint="search"
        maxLength={MAX_SEARCH_CHARS}
        aria-label={text.label}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Escape") return;
          event.preventDefault();
          if (value) onChange("");
          else onClose();
        }}
        className="h-full min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground [&::-webkit-search-cancel-button]:hidden"
      />
      {value && (
        <button
          type="button"
          aria-label={text.clear}
          onClick={() => {
            onChange("");
            input.current?.focus();
          }}
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-secondary transition-colors outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <X aria-hidden className="size-4" />
        </button>
      )}
    </div>
  );
}
