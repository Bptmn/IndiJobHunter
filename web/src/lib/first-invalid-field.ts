/** After a refused save, the first field the API or the form found wrong, highest on the page,
 * scrolled into sight and focused, so the user sees what to fix. */
export function showFirstInvalidField(): void {
  // Once the errors are rendered on their fields.
  requestAnimationFrame(() => {
    const field = document.querySelector<HTMLElement>('[aria-invalid="true"]');
    if (!field) return;
    field.scrollIntoView?.({ block: "center", behavior: "smooth" });
    field.focus({ preventScroll: true });
  });
}
