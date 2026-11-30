import { describe, expect, it } from "vitest";

import { fileAsBase64 } from "@/lib/file-as-base64";

describe("fileAsBase64", () => {
  it("encodes every byte, over several slices", async () => {
    const bytes = Uint8Array.from({ length: 70_000 }, (_, index) => index % 256);
    const encoded = await fileAsBase64(new Blob([bytes]));
    expect(Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0))).toEqual(bytes);
  });
});
