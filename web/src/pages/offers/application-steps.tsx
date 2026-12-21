/** The parts of the application window's left side, shared by the message and the CV: a numbered
 * step, and a chip naming what the AI reads. */
import type { ReactNode } from "react";

export function Step({ number, title, labelFor, children }: { number: number; title: string; labelFor?: string; children: ReactNode }) {
  const Title = labelFor ? "label" : "h4";
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-center gap-2.5">
        <span aria-hidden className="inline-flex size-7 items-center justify-center rounded-full bg-brand-soft text-sm font-bold text-brand">
          {number}
        </span>
        <Title htmlFor={labelFor} className="font-semibold">
          {title}
        </Title>
      </div>
      {children}
    </div>
  );
}

export function Read({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <li className="flex items-center gap-1.5 rounded-full bg-muted px-3 py-1.5">
      {icon}
      {children}
    </li>
  );
}
