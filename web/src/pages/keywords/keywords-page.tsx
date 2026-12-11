/**
 * The words of the search: the keywords the keyword sources search, in order, as many as the API
 * saves (`MAX_KEYWORDS`), and beside them on a laptop the words that set an offer aside by its
 * title (part of the profile). The button at the page's top right (under the step's banner during
 * the onboarding) asks the AI for both from the profile: its suggestions show in each list, added
 * one by one, and stay there when the user goes to another step and back. During the onboarding,
 * the earlier steps asked for them already: they are ready, or on their way, when the step opens. Every change saves at
 * once: adding, removing, keeping a suggestion, and moving a keyword by drag and drop to any place
 * (with the mouse, a finger or the keyboard, announced to screen readers). Generating saves
 * nothing. The onboarding's third step.
 */
import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  type Announcements,
  type DragEndEvent,
  type UniqueIdentifier,
} from "@dnd-kit/core";
import { arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { Check, GripVertical, Plus, Sparkles, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";

import type { Schemas } from "@/api/client";
import { CostNote } from "@/components/cost-note";
import { Field, fieldClasses, FormSection, SaveStatus, TermsInput } from "@/components/form";
import { Page } from "@/components/page";
import { OnboardingSteps } from "@/components/onboarding-steps";
import { ProfileGate } from "@/components/profile-gate";
import { Button } from "@/components/ui/button";
import { useAutoSave } from "@/hooks/use-auto-save";
import { useIsOnboarding } from "@/hooks/use-is-onboarding";
import { useMessages } from "@/i18n";
import { MAX_KEYWORD_CHARS, MAX_KEYWORDS } from "@/lib/caps";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { errorText } from "@/lib/error-text";
import { useKeywordsProposal, useLastKeywordsProposal, useProfile, useProposeSearchKeywords, useSaveProfile, useSaveSearchKeywords, useSearchKeywords } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Profile = Schemas["Profile"];

function sameKeyword(a: string, b: string) {
  return a.toLocaleLowerCase() === b.toLocaleLowerCase();
}

export function KeywordsPage() {
  const messages = useMessages();
  return <ProfileGate title={messages.pages.keywords}><KeywordsEditor /></ProfileGate>;
}

function KeywordsEditor() {
  const messages = useMessages();
  const text = messages.keywords;
  const saved = useSearchKeywords();
  const profile = useProfile();
  const propose = useProposeSearchKeywords();
  // Asked here or by an earlier step of the onboarding.
  const last = useLastKeywordsProposal();
  // The last suggestions, kept by the API through a reload and the other steps.
  const proposal = useKeywordsProposal().data ?? undefined;
  const onboarding = useIsOnboarding();
  const explainIfDemo = useExplainIfDemo();
  const loaded = saved.data && profile.data;
  // Only once the lists are on screen, where its suggestions show.
  const generate = loaded && (
    <Button
      type="button"
      // Under the step's banner, it is the step's own action: filled.
      variant={onboarding ? "default" : "secondary"}
      size={onboarding ? "lg" : "default"}
      className={onboarding ? "self-start" : undefined}
      disabled={last.pending}
      onClick={() => explainIfDemo("keywordGeneration") || propose.mutate()}
    >
      <Sparkles aria-hidden />
      {last.pending ? text.generating : proposal ? text.regenerate : text.generate}
    </Button>
  );
  const notices = last.error !== null && (
    // The API's message is English and for its logs: the interface says it in its own words.
    <p role="alert" className="text-sm font-semibold text-destructive lg:col-span-2">
      {errorText(last.error, text.generateFailed)}
    </p>
  );
  return (
    <Page title={messages.pages.keywords} action={onboarding ? undefined : generate}>
      {/* Says where the suggestions went: under each list, far from the button. */}
      <p role="status" className="sr-only">
        {proposal ? text.suggestionsReady : ""}
      </p>
      {/* The gate shows it once the profile is loaded; a failed refresh keeps the list on screen. */}
      {!saved.data && saved.isError && <p className="text-muted-foreground">{text.loadFailed}</p>}
      {saved.data && profile.data && (
        <KeywordsForm
          saved={saved.data}
          savedProfile={profile.data}
          proposal={proposal}
          notices={notices}
          generate={generate}
        />
      )}
    </Page>
  );
}

function KeywordsForm({
  saved,
  savedProfile,
  proposal,
  notices,
  generate,
}: {
  saved: string[];
  savedProfile: Profile;
  // The AI's suggestions, once asked for: nothing is saved until the user keeps one.
  proposal: Schemas["KeywordsProposal"] | undefined;
  // Why the AI failed: under the onboarding's step, above the lists.
  notices: ReactNode;
  // The button that asks the AI: under the step's banner during the onboarding.
  generate: ReactNode;
}) {
  const messages = useMessages();
  const text = messages.keywords;
  const save = useSaveSearchKeywords();
  const saveProfile = useSaveProfile();
  // The list is one field, its path the empty one.
  const form = useAutoSave({ saved, save: (keywords) => save.mutateAsync(keywords).then((answer) => answer.keywords) });
  const draft = form.draft;
  const listSave = form.field("").save;
  // The title words are part of the profile, saved whole as on the other pages.
  const profileForm = useAutoSave({ saved: savedProfile, save: saveProfile.mutateAsync });
  const titleWords = profileForm.draft.title_exclusions ?? [];
  const titleWordsField = profileForm.field("title_exclusions");
  const hasTitleWord = (term: string) => titleWords.some((other) => sameKeyword(other, term));
  const updateTitleWords = (next: string[]) => profileForm.change("title_exclusions", next);

  const has = (keyword: string) => draft.some((other) => sameKeyword(other, keyword));
  const full = draft.length >= MAX_KEYWORDS;
  const update = (next: string[]) => form.change("", next);
  const [noneKept, setNoneKept] = useState(false);

  const onboarding = useIsOnboarding();
  const navigate = useNavigate();
  // Once the saves under way are done, before leaving the step either way.
  const saveBoth = async () => (await form.saveTexts()) && (await profileForm.saveTexts());
  const next = async () => {
    if (draft.length === 0) {
      setNoneKept(true);
      return;
    }
    if (await saveBoth()) navigate("/sources?onboarding=1");
  };

  const sensors = useSensors(useSensor(PointerSensor), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const position = (id: UniqueIdentifier) => draft.indexOf(String(id)) + 1;
  const announcements: Announcements = {
    onDragStart: ({ active }) => text.pickedUp(String(active.id), position(active.id), draft.length),
    onDragOver: ({ active, over }) => (over ? text.movedTo(String(active.id), position(over.id), draft.length) : undefined),
    onDragEnd: ({ active, over }) => (over ? text.droppedAt(String(active.id), position(over.id), draft.length) : undefined),
    onDragCancel: ({ active }) => text.dragCancelled(String(active.id)),
  };
  const drop = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    update(arrayMove(draft, position(active.id) - 1, position(over.id) - 1));
  };

  const steps = (top: boolean) =>
    onboarding && (
      <div className="flex flex-col gap-2 lg:col-span-2">
        {/* Never busy: a word typed and left is added as the click on "next" takes the focus, and a
            button that turned disabled under the pointer would lose that click; "next" waits for
            the saves itself. */}
        <OnboardingSteps page="keywords" position={top ? "top" : "bottom"} onNext={() => void next()} saveBeforeBack={saveBoth} />
        {top && generate}
        {noneKept && draft.length === 0 && (
          <p role="alert" className="px-2 text-sm text-destructive">
            {messages.onboarding.keywordsRequired}
          </p>
        )}
      </div>
    );

  return (
    // On a laptop the two lists sit side by side; on a narrower screen, one under the other.
    <div className="grid items-start gap-5 lg:grid-cols-2">
      {steps(true)}
      {notices}
      <FormSection title={text.count(draft.length, MAX_KEYWORDS)} description={text.intro}>
        {draft.length > 0 && (
          <DndContext
            sensors={sensors}
            collisionDetection={closestCenter}
            onDragEnd={drop}
            accessibility={{ announcements, screenReaderInstructions: { draggable: text.dragInstructions } }}
          >
            <SortableContext items={draft} strategy={verticalListSortingStrategy}>
              <ol className="flex flex-col gap-1">
                {draft.map((keyword, index) => (
                  <SortableKeyword key={keyword} keyword={keyword} position={index + 1} onRemove={() => update(draft.filter((_, other) => other !== index))} />
                ))}
              </ol>
            </SortableContext>
          </DndContext>
        )}
        {form.issues.map((issue) => (
          <p key={`${issue.field} ${issue.message}`} role="alert" className="text-sm text-destructive">
            {messages.form.issue(issue.message)}
          </p>
        ))}
        <SaveStatus save={listSave} />
        {/* The field right under the list, then the AI's suggestions, as for the title words. */}
        {full ? (
          <p className="text-sm text-muted-foreground">{text.full(MAX_KEYWORDS)}</p>
        ) : (
          <AddKeyword has={has} onAdd={(keyword) => update([...draft, keyword])} addOnLeave={onboarding} />
        )}
        {proposal && (
          <Suggestions
            listName={text.count(draft.length, MAX_KEYWORDS)}
            words={proposal.keywords}
            has={has}
            full={full}
            onKeep={(keyword) => update([...draft, keyword])}
          />
        )}
        <p className="text-sm text-muted-foreground">{text.lookback}</p>
        <CostNote text={messages.costNote.keywords} />
      </FormSection>

      <FormSection title={messages.search.titleExclusions} description={messages.search.titleExclusionsHint}>
        <Field id="title-exclusions" label={messages.search.titleExclusions} errors={titleWordsField.errors} save={titleWordsField.save} labelHidden>
          <TermsInput id="title-exclusions" values={titleWords} invalid={titleWordsField.errors.length > 0} onChange={updateTitleWords} />
        </Field>
        {proposal && proposal.title_exclusions.length > 0 && (
          <Suggestions
            listName={messages.search.titleExclusions}
            words={proposal.title_exclusions}
            has={hasTitleWord}
            full={false}
            onKeep={(term) => updateTitleWords([...titleWords, term])}
          />
        )}
      </FormSection>
      {steps(false)}
    </div>
  );
}

/** A keyword of the list, moved by its handle: dragged, or picked up with Space or Enter. */
function SortableKeyword({ keyword, position, onRemove }: { keyword: string; position: number; onRemove: () => void }) {
  const messages = useMessages();
  const text = messages.keywords;
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({
    id: keyword,
    attributes: { roleDescription: text.roleDescription },
  });
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      className={cn("flex min-h-12 items-center gap-1 rounded-2xl pl-1 hover:bg-muted/60", isDragging && "relative z-10 bg-muted")}
    >
      <button
        type="button"
        ref={setActivatorNodeRef}
        {...attributes}
        {...listeners}
        aria-label={text.move(keyword)}
        // Without touch-action, a finger on the handle would scroll the page instead.
        className="inline-flex size-9 shrink-0 cursor-grab touch-none items-center justify-center rounded-full text-muted-foreground outline-none hover:bg-card focus-visible:ring-3 focus-visible:ring-ring/50 active:cursor-grabbing"
      >
        <GripVertical aria-hidden className="size-4" />
      </button>
      <span aria-hidden className="w-6 shrink-0 text-right text-sm text-muted-foreground tabular-nums">
        {position}
      </span>
      <span className="ml-2 min-w-0 flex-1 font-medium break-words">{keyword}</span>
      <Button type="button" variant="ghost" size="icon" aria-label={text.remove(keyword)} onClick={onRemove}>
        <X aria-hidden />
      </Button>
    </li>
  );
}

function AddKeyword({
  has,
  onAdd,
  addOnLeave,
}: {
  has: (keyword: string) => boolean;
  onAdd: (keyword: string) => void;
  // During the onboarding, a keyword typed and left (for another step) is added, not lost.
  addOnLeave: boolean;
}) {
  const messages = useMessages();
  const text = messages.keywords;
  const [typed, setTyped] = useState("");
  const keyword = typed.trim();
  const problem = keyword.length > MAX_KEYWORD_CHARS ? text.tooLong : keyword && has(keyword) ? text.duplicate : null;

  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!keyword || problem) return;
        onAdd(keyword);
        setTyped("");
      }}
    >
      <label htmlFor="new-keyword" className="sr-only">
        {text.add}
      </label>
      <div className="flex gap-2">
        <input
          id="new-keyword"
          value={typed}
          placeholder={text.add}
          aria-invalid={problem ? true : undefined}
          onChange={(event) => setTyped(event.target.value)}
          onBlur={() => {
            if (!addOnLeave || !keyword || problem) return;
            onAdd(keyword);
            setTyped("");
          }}
          className={cn(fieldClasses, "h-12 min-w-0 placeholder:text-muted-foreground")}
        />
        <Button type="submit" variant="secondary" disabled={!keyword || problem !== null}>
          <Plus aria-hidden />
          {text.addButton}
        </Button>
      </div>
      {problem && (
        <p role="alert" className="text-sm text-destructive">
          {problem}
        </p>
      )}
    </form>
  );
}

/**
 * The AI's suggestions for one list, under it: each a pill with an outline, added with a click, or
 * marked as already kept. A full keyword list adds none.
 */
function Suggestions({
  listName,
  words,
  has,
  full,
  onKeep,
}: {
  // The list they belong to, which names the group for screen readers.
  listName: string;
  words: string[];
  has: (word: string) => boolean;
  full: boolean;
  onKeep: (word: string) => void;
}) {
  const messages = useMessages();
  const text = messages.keywords;
  return (
    <div role="group" aria-label={`${text.suggestions}${messages.ui.colon}${listName}`} className="flex flex-col gap-2.5">
      <div className="flex flex-col gap-0.5">
        <h3 className="inline-flex items-center gap-2 font-semibold text-brand">
          <Sparkles aria-hidden className="size-4" />
          {text.suggestions}
        </h3>
        <p className="text-sm text-muted-foreground">{text.suggestionsHint}</p>
      </div>
      <ul className="flex flex-wrap gap-2">
        {words.map((word) => (
          <li key={word}>
            {has(word) ? (
              <span className="inline-flex min-h-9 items-center gap-1.5 px-2.5 text-sm text-muted-foreground">
                <Check aria-hidden className="size-4" />
                <span className="sr-only">
                  {text.kept}
                  {messages.ui.colon}
                </span>
                {word}
              </span>
            ) : (
              <button
                type="button"
                aria-label={text.keep(word)}
                disabled={full}
                onClick={() => onKeep(word)}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-full border-[1.5px] border-dashed border-muted-foreground/70 py-1 pr-3.5 pl-2.5 text-sm font-medium transition-colors outline-none hover:border-brand hover:text-brand focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-45 disabled:hover:border-muted-foreground/70 disabled:hover:text-current"
              >
                <Plus aria-hidden className="size-4" />
                {word}
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
