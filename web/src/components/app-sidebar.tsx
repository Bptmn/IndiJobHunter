import { CircleHelp, Globe, History, Inbox, ListFilter, LogOut, Search, Settings, UserRound, type LucideIcon } from "lucide-react";
import { NavLink, useLocation } from "react-router";

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";
import { AppLogo } from "@/components/app-logo";
import { useMessages, type Messages } from "@/i18n";
import { useSignOut, useUser } from "@/lib/queries";

type MenuPage = { path: string; label: keyof Messages["nav"]; icon: LucideIcon };

const pages: MenuPage[] = [
  { path: "/offers", label: "offers", icon: Inbox },
  { path: "/profile", label: "profile", icon: UserRound },
  { path: "/criteria", label: "criteria", icon: ListFilter },
  { path: "/keywords", label: "keywords", icon: Search },
  { path: "/sources", label: "sources", icon: Globe },
  { path: "/history", label: "history", icon: History },
  { path: "/settings", label: "settings", icon: Settings },
];

// Pills of 44 px, collapsed to a 44 px round icon.
const menuButtonClasses =
  "h-11 rounded-full px-3.5 text-[15px] font-medium [&_svg]:size-5 group-data-[collapsible=icon]:size-11! group-data-[collapsible=icon]:p-3!";

export function AppSidebar() {
  const messages = useMessages();
  const { pathname } = useLocation();
  // On a phone the sidebar is a drawer: choosing a page closes it.
  const { setOpenMobile } = useSidebar();
  const signOut = useSignOut();
  const user = useUser().data;
  const version = user?.version;
  // A demo has no session to end: anyone may open it.
  const demo = user?.demo ?? false;

  return (
    <Sidebar variant="floating" collapsible="icon" aria-label={messages.nav.label}>
      <SidebarHeader className="flex-row items-center justify-between px-3 pt-4 pb-3 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:px-2">
        <span className="flex items-center gap-2.5 pl-1 text-base font-bold tracking-tight text-foreground group-data-[collapsible=icon]:hidden">
          <AppLogo className="size-7" />
          {messages.appName}
        </span>
        <SidebarTrigger className="size-11 rounded-full [&_svg]:size-5" />
      </SidebarHeader>
      <SidebarContent className="px-3 group-data-[collapsible=icon]:px-2">
        <SidebarMenu className="gap-1.5">
          {pages.map(({ path, label, icon: Icon }) => (
            <SidebarMenuItem key={path}>
              <SidebarMenuButton asChild isActive={pathname.startsWith(path)} tooltip={messages.nav[label]} className={menuButtonClasses}>
                <NavLink to={path} onClick={() => setOpenMobile(false)}>
                  <Icon aria-hidden />
                  <span>{messages.nav[label]}</span>
                </NavLink>
              </SidebarMenuButton>
            </SidebarMenuItem>
          ))}
        </SidebarMenu>
      </SidebarContent>
      <SidebarFooter className="gap-3 px-3 pb-4 group-data-[collapsible=icon]:items-center group-data-[collapsible=icon]:px-2">
        <SidebarMenu className="gap-1.5">
          {/* The FAQ sits at the foot, above signing out, apart from the pages the user works in. */}
          <SidebarMenuItem>
            <SidebarMenuButton asChild isActive={pathname.startsWith("/faq")} tooltip={messages.nav.faq} className={menuButtonClasses}>
              <NavLink to="/faq" onClick={() => setOpenMobile(false)}>
                <CircleHelp aria-hidden />
                <span>{messages.nav.faq}</span>
              </NavLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
          {!demo && (
            <SidebarMenuItem>
              <SidebarMenuButton
                tooltip={messages.nav.signOut}
                className={menuButtonClasses}
                disabled={signOut.isPending}
                onClick={() => signOut.mutate()}
              >
                <LogOut aria-hidden />
                <span>{messages.nav.signOut}</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          )}
        </SidebarMenu>
        {/* The version this install runs, the API's (`GET /me`), which a release's notes name:
            hidden with the labels, and until the API answered. */}
        {version && (
          <p className="px-3.5 text-xs text-muted-foreground group-data-[collapsible=icon]:hidden">{messages.appVersion(version)}</p>
        )}
      </SidebarFooter>
    </Sidebar>
  );
}
