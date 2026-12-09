/**
 * The window that says why a demo does not offer what was clicked (lib/demo-unavailable.ts), with
 * the way to install the app: one for the whole app, in its shell, which reads whether the
 * instance is a demo (`GET /me`) and hands it to the controls with the way to open the window.
 */
import { ArrowUpRight, FlaskConical } from "lucide-react";
import { useCallback, useMemo, useState, type ReactNode } from "react";

import { REPOSITORY_URL } from "@/components/demo-banner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useMessages } from "@/i18n";
import { DemoUnavailableContext, type DemoUnavailable } from "@/lib/demo-unavailable";
import { useUser } from "@/lib/queries";

export function DemoUnavailableProvider({ children }: { children: ReactNode }) {
  const messages = useMessages();
  const text = messages.demo.unavailable;
  const demo = useUser().data?.demo ?? false;
  const [open, setOpen] = useState(false);
  // Kept once the window closes, so its text stays while it fades out.
  const [what, setWhat] = useState<DemoUnavailable>("run");
  const explain = useCallback((chosen: DemoUnavailable) => {
    setWhat(chosen);
    setOpen(true);
  }, []);
  const context = useMemo(() => ({ demo, explain }), [demo, explain]);
  return (
    <DemoUnavailableContext value={context}>
      {children}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2.5">
              <FlaskConical aria-hidden className="size-5 shrink-0" />
              {text.title}
            </DialogTitle>
            <DialogDescription>{text[what]}</DialogDescription>
          </DialogHeader>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={() => setOpen(false)}>
              {messages.ui.close}
            </Button>
            <Button asChild>
              <a href={REPOSITORY_URL} target="_blank" rel="noopener noreferrer">
                {messages.demo.install}
                <ArrowUpRight aria-hidden />
              </a>
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </DemoUnavailableContext>
  );
}
