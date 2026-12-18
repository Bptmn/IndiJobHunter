/**
 * The inbox's search, from the list's toolbar: a Search button after the lowest score (after
 * Filters on the other tabs), which turns green and opens a field on a row of its own under the
 * toolbar; clicked again, it closes the field and clears the search, so no search stays on out of
 * sight. The list follows each key typed: the API keeps the offers of the tab holding every word,
 * each at the start of a word, case and accents ignored (`GET /offers`, `search`), and the tabs'
 * counts follow. The page keeps the words in the address.
 */
import { Search, X } from "lucide-react";
import { useRef, type RefObject } from "react";

import { messages } from "@/messages";
import { MAX_SEARCH_CHARS } from "@/lib/caps";
import { cn } from "@/lib/utils";

export const SEARCH_FIELD_ID = "offer-search";

// The toolbar keeps one row: below 416 px of list (a laptop of 1280 px or narrower, a phone) Search
// shows its icon alone, and below 360 px (1024 px, a phone) Filters too, measured on the list
// (a container); their names stay for screen readers.
export const ICON_ONLY_BELOW = "@max-[22.5rem]:sr-only";
export const ICON_ONLY_PADDING = "@max-[22.5rem]:px-3.5";
const SEARCH_ICON_ONLY_BELOW = "@max-[26rem]:sr-only";
const SEARCH_ICON_ONLY_PADDING = "@max-[26rem]:px-3.5";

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
 * link opens it with words already searched.
 */
export function SearchField({
  value,
  placeholder,
  focusOnOpen,
  onChange,
  onClose,
}: {
  value: string;
  placeholder: string;
  focusOnOpen: boolean;
  onChange: (value: string) => void;
  onClose: () => void;
}) {
  const text = messages.offers.search;
  const input = useRef<HTMLInputElement>(null);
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
