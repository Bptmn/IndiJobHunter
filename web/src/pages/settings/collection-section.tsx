/**
 * How a run collects: how far back a site is read the first time (or after new keywords), a week
 * at most, and the lowest relevance, from 0 to 10, under which a new offer is set aside before
 * being read in full. Each slider saves once released (or moved with the keyboard).
 */
import { FormSection, LabelledSlider, type SliderField } from "@/components/form";
import { useMessages } from "@/i18n";
import { MAX_LOOKBACK_DAYS } from "@/lib/caps";

// The relevance an offer is rated (`RelevanceConfig`, src/indijobhunter/config/settings.py).
const MAX_RELEVANCE = 10;

export function CollectionSection({ firstRunWindow, relevance }: { firstRunWindow: SliderField; relevance: SliderField }) {
  const messages = useMessages();
  const text = messages.settings;
  return (
    <FormSection title={text.collection} description={text.collectionHint}>
      <LabelledSlider
        id="first-run-window"
        label={text.firstRunWindow}
        hint={text.firstRunWindowHint}
        min={1}
        max={MAX_LOOKBACK_DAYS}
        slider={firstRunWindow}
        valueText={messages.shownOffers.days}
      />
      <LabelledSlider
        id="relevance"
        label={text.relevance}
        hint={text.relevanceHint}
        min={0}
        max={MAX_RELEVANCE}
        slider={relevance}
        valueText={(value) => `${value} / ${MAX_RELEVANCE}`}
      />
    </FormSection>
  );
}
