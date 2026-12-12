import { useId } from "react";

const MESSAGES = {
  title: "Before you publish",
  political:
    "Paying to promote a clip about politics, for example boosting it or running it as an ad on a social network, is political advertising. EU rules (Regulation (EU) 2024/900) then require it to be labelled as political advertising and to say who paid for it, and each platform has its own rules for it.",
  electoral:
    "Stricter rules apply during election and referendum periods. In Portugal, political propaganda through commercial advertising is forbidden from the day the decree setting the election date is published, and the Comissão Nacional de Eleições (CNE) oversees it. Check the rules in force before promoting a clip in that period.",
  ai: "Titles and reasons were proposed by AI and are marked as AI-generated in metadata.json. Keep that marking and the link to the original when you publish.",
  disclaimer: "This is general information, not legal advice.",
} as const;

/** What the user must know before publishing an exported clip (MS3 §1.3.3; §1.3.1 and §1.4.1 for the AI marking). */
export function ExportNotice() {
  const titleId = useId();
  return (
    <aside className="export-notice" aria-labelledby={titleId}>
      <h2 className="export-notice__title" id={titleId}>
        {MESSAGES.title}
      </h2>
      <p>{MESSAGES.political}</p>
      <p>{MESSAGES.electoral}</p>
      <p>{MESSAGES.ai}</p>
      <p className="export-notice__small">{MESSAGES.disclaimer}</p>
    </aside>
  );
}