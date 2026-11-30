import { cn } from "@/lib/utils";

// The initials IjH, the j's dot a star. The tile is green in the light theme and dark in the dark
// theme. The same drawing lives in four other files, redone by hand with any change to it:
// `public/favicon.svg` (green), `docs/logo-dark.svg` (dark, the README's on GitHub's dark theme),
// and two images drawn from the green one, `public/apple-touch-icon.png` (on a square without
// rounded corners, 180 px) and the icon of `docs/social-preview.png`.
const LETTERS = "M15 19V45M28 31V47a7 7 0 0 1-7 7M38.5 19V45M49.5 19V45M38.5 32H49.5";
const STAR =
  "M28 15C28.51 18.52 29.98 19.99 33.5 20.5 29.98 21.01 28.51 22.48 28 26 27.49 22.48 26.02 21.01 22.5 20.5 26.02 19.99 27.49 18.52 28 15Z";

/** The app's logo, beside its name: decorative, as the name says it. */
export function AppLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" aria-hidden className={cn("size-8 shrink-0", className)}>
      <rect width="64" height="64" rx="16" className="fill-[#17785d] dark:fill-[#142019]" />
      <path
        d={LETTERS}
        fill="none"
        strokeWidth="4.2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="stroke-white dark:stroke-[#e8eeea]"
      />
      <path d={STAR} className="fill-[#a7ecd0] dark:fill-[#5cc9a2]" />
    </svg>
  );
}
