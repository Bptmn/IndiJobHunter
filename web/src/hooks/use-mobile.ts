// IndiJobHunter: shadcn's hook rewritten on useMediaQuery (useSyncExternalStore), so the first
// render already knows the width (shadcn's renders as a wide screen first, then as a phone).
import { useMediaQuery } from "@/hooks/use-media-query"

const MOBILE_BREAKPOINT = 768

export function useIsMobile() {
  return useMediaQuery(`(max-width: ${MOBILE_BREAKPOINT - 1}px)`)
}
