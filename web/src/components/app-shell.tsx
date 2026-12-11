import { Outlet, useLocation } from "react-router";

import { AppLogo } from "@/components/app-logo";
import { AppSidebar } from "@/components/app-sidebar";
import { DemoBanner } from "@/components/demo-banner";
import { DemoUnavailableProvider } from "@/components/demo-unavailable";
import { PageErrorBoundary } from "@/components/page-error-boundary";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useMessages } from "@/i18n";
import { useLanguageSync } from "@/lib/language";
import { useTimeZoneSync } from "@/lib/time-zone";

/** Every page: the sidebar on the left (a drawer on phones) and the page on the right, under the
 * demo's banner on a demo, where what it does not offer opens a window that says so; the interface
 * in the user's language; and the user's time zone saved once, the browser's. */
export function AppShell() {
  useLanguageSync();
  useTimeZoneSync();
  const messages = useMessages();
  const { pathname } = useLocation();
  return (
    <TooltipProvider>
      <DemoUnavailableProvider>
        <SidebarProvider>
          <AppSidebar />
          {/* `min-w-0`: beside the menu, a page's widest table scrolls in its own box rather than
              widening the page past the window. */}
          <SidebarInset className="min-w-0 bg-background">
            <div className="flex items-center gap-2 px-3 pt-3 md:hidden">
              <SidebarTrigger aria-label={messages.nav.openMenu} className="size-11 rounded-full [&_svg]:size-5" />
              <span className="flex items-center gap-2.5 font-bold tracking-tight">
                <AppLogo className="size-7" />
                {messages.appName}
              </span>
            </div>
            <DemoBanner />
            <PageErrorBoundary key={pathname}>
              <Outlet />
            </PageErrorBoundary>
          </SidebarInset>
        </SidebarProvider>
      </DemoUnavailableProvider>
    </TooltipProvider>
  );
}
