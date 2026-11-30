/**
 * The countries a user can work in, picked from a list named in the interface's language; `max`
 * of them at most (`lib/caps.ts`), and `full` says so in their place.
 */
import { X } from "lucide-react";
import { useEffect, useState } from "react";

import { useMessages } from "@/i18n";
import { matchingPlaces, placeName, placeOptions } from "@/lib/places";
import { cn } from "@/lib/utils";

export function CountriesInput({
  id,
  invalid,
  hasHint,
  values,
  max,
  full,
  onChange,
}: {
  id: string;
  invalid?: boolean;
  hasHint?: boolean;
  values: string[];
  max: number;
  full: string;
  onChange: (values: string[]) => void;
}) {
  // The messages follow the language: a switch renders the field again, the names with it.
  const messages = useMessages();
  const [typed, setTyped] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const shown = matchingPlaces(
    placeOptions().filter((option) => !values.includes(option.code)),
    typed,
  );
  const listId = `${id}-options`;
  const activeId = open && shown[active] ? `${listId}-${shown[active].code}` : undefined;
  // The list scrolls: the option the arrow keys reach stays in sight.
  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView?.({ block: "nearest" });
  }, [activeId]);

  const isFull = values.length >= max;
  const choose = (code: string) => {
    onChange([...values, code]);
    setTyped("");
    setActive(0);
  };

  return (
    <div className="relative">
      <div
        className={cn(
          "flex flex-wrap items-center gap-1.5 rounded-2xl bg-muted p-1.5 focus-within:ring-3 focus-within:ring-ring/50",
          invalid && "ring-2 ring-destructive/70",
        )}
      >
        {values.map((code) => (
          <span
            key={code}
            className="inline-flex min-h-9 max-w-full items-center gap-0.5 rounded-[18px] bg-card py-1 pr-1 pl-3.5 text-[15px] leading-snug font-medium"
          >
            <span className="min-w-0 break-words">{placeName(code)}</span>
            <button
              type="button"
              aria-label={messages.form.remove(placeName(code))}
              onClick={() => onChange(values.filter((other) => other !== code))}
              className="inline-flex size-7 shrink-0 items-center justify-center rounded-full text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              <X aria-hidden className="size-4" />
            </button>
          </span>
        ))}
        {isFull ? (
          <span id={id} className="px-2.5 py-1.5 text-sm text-muted-foreground">
            {full}
          </span>
        ) : (
          <input
            id={id}
            role="combobox"
            autoComplete="off"
            aria-expanded={open && shown.length > 0}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={activeId}
            aria-invalid={invalid || undefined}
            aria-describedby={hasHint ? `${id}-hint` : undefined}
            value={typed}
            placeholder={messages.form.addCountry}
            onChange={(event) => {
              setTyped(event.target.value);
              setActive(0);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onBlur={() => setOpen(false)}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                setOpen(true);
                const step = event.key === "ArrowDown" ? 1 : -1;
                setActive((current) => (shown.length === 0 ? 0 : (current + step + shown.length) % shown.length));
              } else if (event.key === "Enter") {
                event.preventDefault();
                if (open && shown[active]) choose(shown[active].code);
              } else if (event.key === "Escape") {
                setOpen(false);
              } else if (event.key === "Backspace" && typed === "" && values.length > 0) {
                onChange(values.slice(0, -1));
              }
            }}
            className="h-9 min-w-0 flex-1 basis-40 bg-transparent px-2.5 outline-none placeholder:text-muted-foreground"
          />
        )}
      </div>
      {!isFull && open && shown.length > 0 && (
        <ul id={listId} role="listbox" className="absolute inset-x-0 top-full z-20 mt-1.5 max-h-72 overflow-y-auto overscroll-contain rounded-2xl bg-popover p-1.5 text-popover-foreground ring-1 ring-border">
          {shown.map((option, index) => (
            <li
              key={option.code}
              id={`${listId}-${option.code}`}
              role="option"
              aria-selected={index === active}
              // Chosen on press, before the input's blur closes the list.
              onMouseDown={(event) => {
                event.preventDefault();
                choose(option.code);
              }}
              onMouseEnter={() => setActive(index)}
              className={cn("cursor-pointer rounded-xl px-3 py-2", index === active && "bg-accent")}
            >
              {option.name}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
