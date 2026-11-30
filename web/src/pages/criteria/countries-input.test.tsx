import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { CountriesInput } from "@/pages/criteria/countries-input";
import { MAX_COUNTRIES } from "@/lib/caps";
import { browserCountry, matchingPlaces, placeOptions } from "@/lib/places";

function Picker({ initial }: { initial: string[] }) {
  const [values, setValues] = useState(initial);
  return (
    <>
      <CountriesInput id="countries" values={values} max={MAX_COUNTRIES} full="full" onChange={setValues} />
      <output>{values.join(",")}</output>
    </>
  );
}

describe("the countries picker", () => {
  it("shows chosen codes by name and adds a country found by its name", () => {
    render(<Picker initial={["FR"]} />);
    expect(screen.getByText("France")).toBeTruthy();

    const input = screen.getByRole("combobox");
    fireEvent.change(input, { target: { value: "belg" } });
    expect(screen.getByRole("option", { name: "Belgium" })).toBeTruthy();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByText("FR,BE")).toBeTruthy();
  });

  it("removes a country, by its button or with Backspace in the empty field", () => {
    render(<Picker initial={["FR", "150", "BE"]} />);
    fireEvent.click(screen.getByRole("button", { name: "Remove “Europe”" }));
    expect(screen.getByText("FR,BE")).toBeTruthy();
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "Backspace" });
    expect(screen.getByText("FR")).toBeTruthy();
  });
});

describe("places", () => {
  it("offer Europe and the world first, and find a name without its accents", () => {
    const options = placeOptions();
    expect(options.slice(0, 2).map((option) => option.code)).toEqual(["150", "001"]);
    expect(matchingPlaces(options, "aland")[0]?.code).toBe("AX");
  });

  it("take the browser's country from its language", () => {
    expect(browserCountry(["fr-BE", "fr"])).toBe("BE");
    expect(browserCountry(["fr"])).toBe("FR");
    expect(browserCountry(["not a tag", "de"])).toBe("DE");
  });
});
