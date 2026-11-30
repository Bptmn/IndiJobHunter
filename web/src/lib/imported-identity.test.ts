import { describe, expect, it } from "vitest";

import { withImported } from "@/lib/imported-identity";

const current = { name: "Sam", title: "", summary: "Déjà écrit.", skills: ["dbt"], experiences: [], languages: ["fr", "en"] };

describe("an identity filled from a LinkedIn import", () => {
  it("takes what the profile tells and keeps a field it does not", () => {
    const imported = { name: "Sam Lee", title: "Data Engineer", summary: "", skills: ["Airflow"], experiences: ["Acme"], languages: [] };
    expect(withImported(current, imported)).toEqual({
      name: "Sam Lee",
      title: "Data Engineer",
      summary: "Déjà écrit.",
      skills: ["Airflow"],
      experiences: ["Acme"],
      languages: ["fr", "en"],
    });
  });
});
