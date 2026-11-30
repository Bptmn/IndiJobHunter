/**
 * How a run collects: the lowest relevance, from 0 to 10, under which a new offer is set aside
 * before being read in full. The slider saves once released (or moved with the keyboard).
 */
import { FormSection, LabelledSlider, type SliderField } from "@/components/form";
import { useMessages } from "@/i18n";

// The relevance an offer is rated (`RelevanceConfig`, src/indijobhunter/config/settings.py).
const MAX_RELEVANCE = 10;

export function CollectionSection({ relevance }: { relevance: SliderField }) {
  const messages = useMessages();
  const text = messages.settings;
  return (
    <FormSection title={text.collection} description={text.collectionHint}>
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
