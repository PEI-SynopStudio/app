import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { CaptionOptions } from "../../components/CaptionOptions";
import { CheckboxField, Field, SelectField, TextareaField } from "../../components/Field";
import { FormatPicker } from "../../components/FormatPicker";
import { FormSection } from "../../components/FormSection";
import { IconArrowLeft } from "../../components/Icons";
import { SupportingFilesField } from "../../components/SupportingFilesField";
import { VideoRangeField } from "../../components/VideoRangeField";
import { VideoSourceField, type VideoSource } from "../../components/VideoSourceField";
import { DEFAULT_CAPTIONS, LANGUAGES, type AspectRatio, type CaptionSettings, type Language } from "../../data/options";
import { usePageEnter } from "../../hooks/useMotion";
import { CLIP_TOPIC_MAX_LENGTH } from "../../lib/clips";
import { shake, useGSAP } from "../../lib/gsap";
import { projectPath } from "../../lib/paths";
import {
  createProject,
  createProjectErrorMessage,
  DEFAULT_LANGUAGE,
  LICENSE_TYPES,
  PROJECT_AUTHOR_MAX_LENGTH,
  PROJECT_DESCRIPTION_MAX_LENGTH,
  PROJECT_TITLE_MAX_LENGTH,
  type LicenseType,
  type ProjectCreate,
} from "../../lib/projects";
import { ingestionSourceOf, startIngestion } from "../../lib/uploadManager";
import { clearCustomValidity, validateForm } from "../../lib/validation";
import { toTimecodes, type ImportRange } from "../../lib/videoSource";

const SPEAKER_SEPARATOR = ",";
const SOURCE_MISSING = "Add a video file or a link to continue.";
const SPEAKER_MESSAGES = {
  missing: "Add at least one speaker.",
  tooLong: `Each speaker's name can have at most ${PROJECT_AUTHOR_MAX_LENGTH} characters.`,
} as const;

/** "Ana Silva, Rui Costa" → ["Ana Silva", "Rui Costa"] */
function splitSpeakers(text: string): string[] {
  return text
    .split(SPEAKER_SEPARATOR)
    .map((name) => name.trim())
    .filter(Boolean);
}

export function NewProject() {
  const navigate = useNavigate();
  const pageRef = useRef<HTMLDivElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const sourceRef = useRef<HTMLDivElement>(null);
  const [source, setSource] = useState<VideoSource | null>(null);
  const [sourceError, setSourceError] = useState<string | null>(null);
  // Empty = the whole video; null = the typed times aren't a valid range yet.
  const [range, setRange] = useState<ImportRange | null>({});
  const [language, setLanguage] = useState<Language>(DEFAULT_LANGUAGE);
  const [materials, setMaterials] = useState<File[]>([]);
  const [description, setDescription] = useState("");
  const [format, setFormat] = useState<AspectRatio>("9:16");
  const [captions, setCaptions] = useState<CaptionSettings | null>(DEFAULT_CAPTIONS);
  const [licenceConfirmed, setLicenceConfirmed] = useState(false);
  const [authorshipConfirmed, setAuthorshipConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  usePageEnter(pageRef);

  const { contextSafe } = useGSAP({ scope: formRef });

  function changeSource(next: VideoSource | null) {
    setSource(next);
    setRange({}); // a new video starts with all of it selected
  }

  async function submit(data: ProjectCreate, video: VideoSource, importRange: ImportRange) {
    setSubmitting(true);
    setSubmitError(null);
    try {
      const project = await createProject(data);
      // The import runs outside this page, so it goes on while the Video section of the project's page shows it.
      startIngestion(project.id, ingestionSourceOf(video), toTimecodes(importRange));
      navigate(projectPath(project.id));
    } catch (error) {
      setSubmitError(createProjectErrorMessage(error));
      setSubmitting(false);
    }
  }

  const handleSubmit = contextSafe((event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    const form = event.currentTarget;
    if (!source) {
      setSourceError(SOURCE_MISSING);
      shake(sourceRef.current);
      return;
    }
    if (range === null) {
      // The range field already says what is wrong.
      shake(sourceRef.current);
      return;
    }
    if (!validateForm(form)) {
      shake(form);
      return;
    }

    const speakersInput = form.elements.namedItem("speakers") as HTMLInputElement;
    const speakers = splitSpeakers(speakersInput.value);
    const speakersProblem =
      speakers.length === 0
        ? SPEAKER_MESSAGES.missing
        : speakers.some((name) => name.length > PROJECT_AUTHOR_MAX_LENGTH)
          ? SPEAKER_MESSAGES.tooLong
          : null;
    if (speakersProblem) {
      speakersInput.setCustomValidity(speakersProblem);
      speakersInput.reportValidity();
      shake(form);
      return;
    }

    const fields = new FormData(form);
    // TODO(api): supporting materials (FR03, POST /projects/{id}/documents) are not sent yet.
    void submit(
      {
        title: String(fields.get("title")),
        author: String(fields.get("author")),
        speakers,
        recording_date: String(fields.get("recordingDate")),
        license_type: String(fields.get("licenseType")) as LicenseType,
        copyright_notice: String(fields.get("copyrightNotice")),
        licence_confirmed: licenceConfirmed,
        authorship_confirmed: authorshipConfirmed,
        description,
        aspect_ratio: format,
        language,
        caption_style: captions?.style ?? null,
      },
      source,
      range,
    );
  });

  return (
    <div className="page page--narrow" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <Link to="/app" className="back-link">
            <IconArrowLeft /> Projects
          </Link>
          <h1 className="page-title">New Project</h1>
          <p className="page-subtitle">
            Add a long video and we'll generate short clips from it. Only need a summary?{" "}
            <Link to="/app/summarize">Summarize it instead</Link>.
          </p>
        </div>
      </header>

      <form ref={formRef} className="form" noValidate onSubmit={handleSubmit} onInput={clearCustomValidity}>
        <FormSection id="video" title="Video" description="Upload a long recording or paste a link to it.">
          <VideoSourceField ref={sourceRef} onChange={changeSource} error={sourceError} onError={setSourceError} />
          {source && <VideoRangeField source={source} value={range ?? {}} onChange={setRange} />}
        </FormSection>

        <FormSection id="details" title="Details">
          <Field
            label="Title"
            name="title"
            required
            maxLength={PROJECT_TITLE_MAX_LENGTH}
            placeholder="Ex.: Interview — Episode 13"
          />
          <TextareaField
            label="Description"
            name="description"
            rows={4}
            maxLength={PROJECT_DESCRIPTION_MAX_LENGTH}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Optional — what the clips should focus on, e.g. the speaker's points on public transport."
            hint={`${description.length}/${PROJECT_DESCRIPTION_MAX_LENGTH} · Up to ${CLIP_TOPIC_MAX_LENGTH} characters, it is suggested as the clips' subject.`}
          />
          <SelectField
            label="Spoken language"
            name="language"
            value={language}
            onChange={(event) => setLanguage(event.target.value as Language)}
            hint="The language the speakers use. The transcript and subtitles follow it."
          >
            {LANGUAGES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </SelectField>
        </FormSection>

        {/* FR01: nothing is processed without the licence and the authorship confirmed. */}
        <FormSection
          id="rights"
          title="Authorship and licence"
          description="Required before the video is processed. These details stay with the project for auditing."
        >
          <Field
            label="Author"
            name="author"
            required
            maxLength={PROJECT_AUTHOR_MAX_LENGTH}
            placeholder="Ex.: Faculty of Engineering, University of Porto"
          />
          <Field
            label="Speakers"
            name="speakers"
            required
            placeholder="Ex.: Ana Silva, Rui Costa"
            hint="Separate the names with commas."
          />
          <Field label="Recording date" name="recordingDate" type="date" required />
          <SelectField label="Licence" name="licenseType" required defaultValue="">
            <option value="" disabled>
              Choose the licence
            </option>
            {LICENSE_TYPES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </SelectField>
          <Field
            label="Copyright notice"
            name="copyrightNotice"
            required
            placeholder="Ex.: © 2026 University of Porto. All rights reserved."
          />
          <CheckboxField
            name="licenceConfirmed"
            required
            checked={licenceConfirmed}
            onChange={(event) => setLicenceConfirmed(event.target.checked)}
          >
            I confirm this licence lets me use the recording to create and publish clips.
          </CheckboxField>
          <CheckboxField
            name="authorshipConfirmed"
            required
            checked={authorshipConfirmed}
            onChange={(event) => setAuthorshipConfirmed(event.target.checked)}
          >
            I confirm the authorship details are correct and that I own the recording or am authorised to use it.
          </CheckboxField>
        </FormSection>

        <FormSection id="format" title="Format" description="How the clips will be framed. You can change it per clip later.">
          <FormatPicker value={format} onChange={setFormat} />
        </FormSection>

        <FormSection id="subtitles" title="Subtitles">
          <CaptionOptions value={captions} onChange={setCaptions} />
        </FormSection>

        <FormSection
          id="materials"
          title="Supporting materials"
          optional
          description="Slides, reports or scripts help the AI understand the context and pick better moments."
        >
          <SupportingFilesField files={materials} onChange={setMaterials} />
        </FormSection>

        {submitError && (
          <p className="form-error" role="alert">
            {submitError}
          </p>
        )}

        <div className="form-actions" data-enter>
          <Link to="/app" className="btn btn--ghost">
            Cancel
          </Link>
          <button
            type="submit"
            className="btn btn--primary"
            disabled={!licenceConfirmed || !authorshipConfirmed || submitting}
          >
            {submitting ? "Creating…" : "Create Project"}
          </button>
        </div>
      </form>
    </div>
  );
}
