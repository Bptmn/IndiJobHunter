/**
 * The home area of hybrid and onsite work: a city, found as one types its name in any language
 * (`GET /cities`), and a distance around it. The city shows by its name (`GET /cities/{id}`); a
 * city chosen without a distance takes `DEFAULT_RADIUS_KM`.
 */
import { ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { fieldClasses } from "@/components/form";
import { useMessages } from "@/i18n";
import { DEFAULT_RADIUS_KM, RADII_KM } from "@/lib/home-area";
import { placeName } from "@/lib/places";
import { useCity, useCitySearch, useFindCities } from "@/lib/queries";
import { cn } from "@/lib/utils";

type HomeArea = Schemas["HomeArea"];
type City = Schemas["CityInfo"];

/** A city as the list names it: "Saint-Denis, Île-de-France, France". */
function cityLabel(city: City) {
  return [city.name, city.region, placeName(city.country)].filter(Boolean).join(", ");
}

export function HomeAreaInput({ id, invalid, value, onChange }: { id: string; invalid?: boolean; value: HomeArea | null | undefined; onChange: (value: HomeArea) => void }) {
  const messages = useMessages();
  const text = messages.workMode;
  const chosen = useCity(value?.city_id).data;
  // What the user types; null while they are not typing, the chosen city's name showing then.
  const [typed, setTyped] = useState<string | null>(null);
  // The same, read when an answer lands after the Enter that waited for it.
  const typedNow = useRef<string | null>(null);
  const type = (value: string | null) => {
    typedNow.current = value;
    setTyped(value);
  };
  const [active, setActive] = useState(0);
  const search = useCitySearch(typed ?? "");
  const shown = typed?.trim() ? (search.data ?? []) : [];
  // While the answer to what was just typed is on its way, the list is the previous one's: an
  // Enter pressed then chooses from the answer once it lands, or a fast "Metz" would choose
  // "Met"'s first city. Typing on, or leaving the field, drops it.
  const answered = !search.isPlaceholderData;
  const findCities = useFindCities();
  const open = shown.length > 0;
  const listId = `${id}-options`;
  const activeId = open && shown[active] ? `${listId}-${shown[active].id}` : undefined;
  // The list scrolls: the option the arrow keys reach stays in sight.
  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView?.({ block: "nearest" });
  }, [activeId]);

  // A distance set elsewhere (the CLI's file) is offered too, in its place.
  const radius = value?.radius_km ?? DEFAULT_RADIUS_KM;
  const radii = RADII_KM.includes(radius) ? RADII_KM : [...RADII_KM, radius].sort((a, b) => a - b);

  const choose = (city: City) => {
    onChange({ city_id: city.id, radius_km: radius });
    type(null);
    setActive(0);
  };
  const chooseOnceAnswered = (asked: string) =>
    findCities(asked).then(
      (cities) => typedNow.current === asked && cities[0] && choose(cities[0]),
      () => undefined, // the list says nothing either: the user types on
    );

  return (
    <div className="flex flex-wrap items-center gap-3">
      <div className="relative min-w-0 flex-1 basis-64">
        <input
          id={id}
          role="combobox"
          autoComplete="off"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={activeId}
          aria-invalid={invalid || undefined}
          aria-describedby={`${id}-hint`}
          value={typed ?? (chosen ? cityLabel(chosen) : "")}
          placeholder={text.cityPlaceholder}
          onChange={(event) => {
            type(event.target.value);
            setActive(0);
          }}
          onBlur={() => type(null)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              const step = event.key === "ArrowDown" ? 1 : -1;
              setActive((current) => (shown.length === 0 ? 0 : (current + step + shown.length) % shown.length));
            } else if (event.key === "Enter") {
              event.preventDefault();
              if (!answered && typed?.trim()) void chooseOnceAnswered(typed);
              else if (shown[active]) choose(shown[active]);
            } else if (event.key === "Escape") {
              type(null);
            }
          }}
          className={cn(fieldClasses, "h-12 placeholder:text-muted-foreground")}
        />
        {open && (
          <ul id={listId} role="listbox" aria-busy={!answered || undefined} className="absolute inset-x-0 top-full z-20 mt-1.5 max-h-72 overflow-y-auto overscroll-contain rounded-2xl bg-popover p-1.5 text-popover-foreground ring-1 ring-border">
            {shown.map((city, index) => (
              <li
                key={city.id}
                id={`${listId}-${city.id}`}
                role="option"
                aria-selected={index === active}
                // Chosen on press, before the input's blur closes the list.
                onMouseDown={(event) => {
                  event.preventDefault();
                  choose(city);
                }}
                onMouseEnter={() => setActive(index)}
                className={cn("cursor-pointer rounded-xl px-3 py-2", index === active && "bg-accent")}
              >
                {cityLabel(city)}
              </li>
            ))}
          </ul>
        )}
      </div>
      <span className="flex items-center gap-3">
        <label htmlFor={`${id}-radius`} className="text-muted-foreground">
          {text.radius}
        </label>
        <span className="relative">
          <select
            id={`${id}-radius`}
            value={radius}
            disabled={!value}
            onChange={(event) => value && onChange({ ...value, radius_km: Number(event.target.value) })}
            className={cn(fieldClasses, "h-12 w-auto min-w-28 appearance-none pr-11 font-semibold tabular-nums disabled:opacity-60")}
          >
            {radii.map((km) => (
              <option key={km} value={km}>
                {text.km(km)}
              </option>
            ))}
          </select>
          <ChevronDown aria-hidden className="pointer-events-none absolute top-1/2 right-4 size-4 -translate-y-1/2 text-muted-foreground" />
        </span>
      </span>
    </div>
  );
}
