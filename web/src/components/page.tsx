import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * A page of the app: its title, an optional action on the right, then its content. `narrow` keeps
 * the header to the width of a narrow content (`max-w-3xl`), so its action lines up with it;
 * `headerHiddenBelowLg` shows the header only from Tailwind's `lg` on (below, screen readers still
 * read the title).
 */
export function Page({
  title,
  action,
  narrow = false,
  headerHiddenBelowLg = false,
  children,
}: {
  title: string;
  action?: ReactNode;
  narrow?: boolean;
  headerHiddenBelowLg?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-6 px-4 pt-5 pb-12 md:px-9 md:pt-9">
      <header className={cn("flex flex-wrap items-center justify-between gap-4", narrow && "max-w-3xl", headerHiddenBelowLg && "max-lg:sr-only")}>
        <h1 className="text-[28px] leading-tight font-bold tracking-[-0.03em] md:text-[34px]">{title}</h1>
        {action}
      </header>
      {children}
    </div>
  );
}
