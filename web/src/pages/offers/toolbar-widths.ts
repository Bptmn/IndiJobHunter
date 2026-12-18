/**
 * The widths at which the inbox's toolbar (Filters, the lowest score shown, Search) keeps one row,
 * measured on the list, a container: below 416 px of list (a laptop of 1280 px or narrower, a
 * phone) Search shows its icon alone, and below 360 px (1024 px, a phone) Filters too. Their names
 * stay for screen readers.
 */
export const FILTERS_ICON_ONLY_BELOW = "@max-[22.5rem]:sr-only";
export const FILTERS_ICON_ONLY_PADDING = "@max-[22.5rem]:px-3.5";
export const SEARCH_ICON_ONLY_BELOW = "@max-[26rem]:sr-only";
export const SEARCH_ICON_ONLY_PADDING = "@max-[26rem]:px-3.5";
