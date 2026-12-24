// Every sentence of the interface, in English and in French.
const TEXT = {
  en: {
    language: "Français", doubts: (n) => (n === 0 ? "Nothing left to settle" : n === 1 ? "1 doubt to settle" : `${n} doubts to settle`),
    noDocument: "The shell is empty", startText: "Add a PDF: each document gets a chamber, and each field a band. What Snail is not sure of turns red.",
    add: "Add PDFs", samples: "Try with 30 fictional documents", search: "Find a document", bands: "Show one field",
    reading: (name, i, n) => `Reading ${name} (${i} of ${n})`, failed: (name, why) => `${name}: ${why}`, known: (name) => `${name} was already here`,
    noMatch: "No document matches.", sure: "Read with certainty", settled: "Checked", unnamed: "No field was read",
    newer: "Previous documents", older: "Next documents", shellPage: (i, n) => `Shell ${i} of ${n}`, close: "Close",
    back: "Back to the shell", undo: "Undo", next: "Next document", export: "Export", page: (i, n) => `Page ${i} of ${n}`,
    previousPage: "Previous page", nextPage: "Next page", zoomIn: "Larger", zoomOut: "Smaller", document: "Page of the document",
    docDone: "No doubt in this document", docDoubts: (n) => (n === 1 ? "1 doubt in this document" : `${n} doubts in this document`),
    nothing: "Nothing found", absent: "Not in the document", accept: "Accept", write: "Write it", correct: "Correct", change: "Change",
    confirmAbsent: "Confirm it is absent", reject: "Not in the document", allAbsent: (n) => `Confirm the ${n} absences`, save: "Save", cancel: "Cancel",
    point: "Click the right line on the page, or:", pointChange: "Click another line on the page, or write the value.", take: (text) => `Use: ${text}`,
    accepted: "Accepted", edited: "Corrected", rejected: "Absence confirmed", noPlace: "This value has no place in the document",
    history: (n) => `History (${n})`, proposal: "Read by Snail", actions: { accept: "accepted", edit: "corrected", reject: "confirmed absent", restore: "went back to" },
    unread: (pages) => `Pictures could not be read on page ${pages}.`, conflict: "This field changed in another window. Here is its latest state.",
    offline: "Snail does not answer. Is it still running?", missing: "This document does not exist.", dateHint: "2026-06-08",
    refused: { schema_violation: "This is not a valid value for this field.", ambiguous: "This value can be read in two ways. Choose one:", empty: "Write a value, or confirm that it is absent." },
    reasons: { missing_evidence: "No known label on the page", conflict: "Several values in the document", schema_violation: "This value is not possible", ambiguous: "Not certain that this is the right value",
      possibly_truncated: "The text may go on after this", unread_content: "A picture could not be read", low_confidence: "Hard to read", rule_timeout: "The search took too long", reviewer_requested: "Somebody asked for a check" },
    twoDates: "Day and month may be swapped", impossibleDate: "This date does not exist", heading: "No label: this is the largest text of the page",
    fields: { reference: "Reference", title: "Title", revision: "Revision", issue_date: "Issue date" },
  },
  fr: {
    language: "English", doubts: (n) => (n === 0 ? "Aucun doute à trancher" : n === 1 ? "1 doute à trancher" : `${n} doutes à trancher`),
    noDocument: "La coquille est vide", startText: "Ajoutez un PDF : chaque document reçoit une loge, chaque champ une bande. Ce dont Snail n'est pas sûr devient rouge.",
    add: "Ajouter des PDF", samples: "Essayer avec 30 documents fictifs", search: "Chercher un document", bands: "Montrer un seul champ",
    reading: (name, i, n) => `Lecture de ${name} (${i} sur ${n})`, failed: (name, why) => `${name} : ${why}`, known: (name) => `${name} était déjà là`,
    noMatch: "Aucun document ne correspond.", sure: "Lu avec certitude", settled: "Vérifié", unnamed: "Aucun champ lu",
    newer: "Documents précédents", older: "Documents suivants", shellPage: (i, n) => `Coquille ${i} sur ${n}`, close: "Fermer",
    back: "Retour à la coquille", undo: "Annuler", next: "Document suivant", export: "Exporter", page: (i, n) => `Page ${i} sur ${n}`,
    previousPage: "Page précédente", nextPage: "Page suivante", zoomIn: "Agrandir", zoomOut: "Réduire", document: "Page du document",
    docDone: "Aucun doute dans ce document", docDoubts: (n) => (n === 1 ? "1 doute dans ce document" : `${n} doutes dans ce document`),
    nothing: "Rien trouvé", absent: "Absent du document", accept: "Accepter", write: "Saisir", correct: "Corriger", change: "Modifier",
    confirmAbsent: "Confirmer l'absence", reject: "Absent du document", allAbsent: (n) => `Confirmer les ${n} absences`, save: "Valider", cancel: "Fermer",
    point: "Cliquez la bonne ligne sur la page, ou :", pointChange: "Cliquez une autre ligne sur la page, ou écrivez la valeur.", take: (text) => `Prendre : ${text}`,
    accepted: "Accepté", edited: "Corrigé", rejected: "Absence confirmée", noPlace: "Cette valeur n'a pas de place dans le document",
    history: (n) => `Historique (${n})`, proposal: "Lu par Snail", actions: { accept: "a accepté", edit: "a corrigé en", reject: "a confirmé l'absence", restore: "est revenu à" },
    unread: (pages) => `Des images n'ont pas pu être lues page ${pages}.`, conflict: "Ce champ a changé dans une autre fenêtre. Voici son dernier état.",
    offline: "Snail ne répond pas. Est-il toujours lancé ?", missing: "Ce document n'existe pas.", dateHint: "2026-06-08",
    refused: { schema_violation: "Cette valeur n'est pas possible pour ce champ.", ambiguous: "Cette valeur se lit de deux façons. Choisissez :", empty: "Écrivez une valeur, ou confirmez son absence." },
    reasons: { missing_evidence: "Aucune étiquette reconnue sur la page", conflict: "Plusieurs valeurs dans le document", schema_violation: "Cette valeur n'est pas possible", ambiguous: "Pas certain que ce soit la bonne valeur",
      possibly_truncated: "Le texte continue peut-être après", unread_content: "Une image n'a pas pu être lue", low_confidence: "Caractères difficiles à lire", rule_timeout: "La recherche a pris trop de temps", reviewer_requested: "Une vérification a été demandée" },
    twoDates: "Le jour et le mois peuvent être inversés", impossibleDate: "Cette date n'existe pas", heading: "Pas d'étiquette : c'est le texte le plus gros de la page",
    fields: { reference: "Référence", title: "Titre", revision: "Révision", issue_date: "Date d'émission" },
  },
};

const stored = () => { try { return localStorage.getItem("snail-language"); } catch { return null; } };
export let lang = stored() ?? (navigator.language.startsWith("fr") ? "fr" : "en");
export let t = TEXT[lang] ?? TEXT.en;
export function switchLanguage() {
  lang = lang === "fr" ? "en" : "fr";
  t = TEXT[lang];
  try { localStorage.setItem("snail-language", lang); } catch { /* private window */ }
}
export const locale = () => (lang === "fr" ? "fr-FR" : "en-GB");
export const fieldName = (name) => t.fields[name] ?? name.replaceAll("_", " ");
const isDate = (value) => typeof value === "string" && /^\d{4}-\d\d-\d\d$/.test(value);
export const readable = (value) => (isDate(value)
  ? new Date(`${value}T12:00`).toLocaleDateString(locale(), { day: "numeric", month: "long", year: "numeric" })
  : String(value));
export function reasonText(field) {
  const dates = field.candidates?.length && field.candidates.every(isDate);
  if (field.reason === "ambiguous" && dates) return t.twoDates;
  if (field.reason === "ambiguous" && field.detail?.includes("largest text")) return t.heading;
  if (field.reason === "schema_violation" && field.detail?.endsWith("is not a date")) return t.impossibleDate;
  const sure = field.reason === "low_confidence" && typeof field.confidence === "number" && field.confidence < 0.75;
  return (t.reasons[field.reason] ?? field.reason) + (sure ? ` (${Math.round(field.confidence * 100)} %)` : "");
}
