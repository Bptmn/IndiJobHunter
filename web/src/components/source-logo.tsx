/**
 * The logo of a source: the site's own icon, which its source module provides through the API, as
 * it is, with no background or frame around it, and its variant on the dark theme when the icon is
 * too dark to read there. Information, not a link: in an offer's detail, the page wraps each logo
 * in a link to the offer on that site.
 */
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useSourceName, useSources } from "@/lib/queries";
import { cn } from "@/lib/utils";

const sizeClasses = {
  md: "size-10",
  sm: "size-6",
};

function LogoImages({ logo, logoOnDark, className }: { logo: string; logoOnDark?: string | null; className: string }) {
  if (!logoOnDark) return <img src={logo} alt="" className={className} />;
  return (
    <>
      <img src={logo} alt="" className={cn(className, "dark:hidden")} />
      <img src={logoOnDark} alt="" className={cn(className, "hidden dark:block")} />
    </>
  );
}

/**
 * The logo of `source`, its name on hover; nothing for a source without a logo. Next to the name
 * written out, it is `decorative`: no tooltip, and screen readers skip it.
 */
export function SourceLogo({
  source,
  size = "md",
  decorative = false,
  className,
}: {
  source: string;
  size?: keyof typeof sizeClasses;
  decorative?: boolean;
  className?: string;
}) {
  const sources = useSources();
  const sourceName = useSourceName();
  const info = sources.data?.find((candidate) => candidate.name === source);
  if (!info?.logo) return null;
  const images = <LogoImages logo={info.logo} logoOnDark={info.logo_on_dark} className={cn("object-contain", sizeClasses[size])} />;
  const frame = cn("inline-flex shrink-0", className);
  if (decorative) {
    return (
      <span aria-hidden className={frame}>
        {images}
      </span>
    );
  }
  return (
    <Tooltip delayDuration={400}>
      <TooltipTrigger asChild>
        <span role="img" aria-label={sourceName(source)} className={frame}>
          {images}
        </span>
      </TooltipTrigger>
      <TooltipContent side="top" sideOffset={4}>
        {sourceName(source)}
      </TooltipContent>
    </Tooltip>
  );
}
