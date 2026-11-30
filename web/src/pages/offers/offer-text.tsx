import Markdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";

import { cn } from "@/lib/utils";

/**
 * An offer's text, stored as Markdown by the sources so its layout survives: paragraphs, headings,
 * lists, bold and italics, and the tables and strikethrough of GitHub's Markdown (remark-gfm). The
 * text comes from third parties: raw HTML is never rendered, and links (GFM's bare addresses too)
 * and images are dropped (their text stays), so the only links of an offer are its sources.
 * A single newline is a line break, which also keeps the texts collected before as plain lines.
 */
export function OfferText({ children, className }: { children: string; className?: string }) {
  return (
    <div
      className={cn(
        "flex max-w-prose flex-col gap-3 text-base leading-relaxed break-words",
        "[&_h1]:pt-2 [&_h1]:text-lg [&_h1]:font-bold [&_h2]:pt-2 [&_h2]:text-lg [&_h2]:font-bold",
        "[&_h3]:pt-1 [&_h3]:font-bold [&_h4]:font-semibold [&_h5]:font-semibold [&_h6]:font-semibold",
        "[&_strong]:font-semibold [&_em]:italic [&_del]:line-through",
        "[&_ul]:flex [&_ul]:list-disc [&_ul]:flex-col [&_ul]:gap-1 [&_ul]:pl-6",
        "[&_ol]:flex [&_ol]:list-decimal [&_ol]:flex-col [&_ol]:gap-1 [&_ol]:pl-6",
        "[&_li>ol]:pt-1 [&_li>ul]:pt-1 [&_li::marker]:text-muted-foreground",
        "[&_blockquote]:border-l-2 [&_blockquote]:border-muted [&_blockquote]:pl-4 [&_blockquote]:text-muted-foreground",
        "[&_code]:rounded-md [&_code]:bg-muted [&_code]:px-1 [&_code]:text-[0.9em]",
        "[&_pre]:overflow-x-auto [&_pre]:rounded-2xl [&_pre]:bg-muted [&_pre]:p-4 [&_pre_code]:bg-transparent [&_pre_code]:p-0",
        "[&_table]:block [&_table]:overflow-x-auto [&_td]:border [&_td]:border-muted [&_td]:px-2 [&_td]:py-1",
        "[&_th]:border [&_th]:border-muted [&_th]:px-2 [&_th]:py-1 [&_th]:font-semibold",
        "[&_hr]:border-muted",
        className,
      )}
    >
      <Markdown remarkPlugins={[remarkGfm, remarkBreaks]} disallowedElements={["a", "img"]} unwrapDisallowed skipHtml>
        {children}
      </Markdown>
    </div>
  );
}
