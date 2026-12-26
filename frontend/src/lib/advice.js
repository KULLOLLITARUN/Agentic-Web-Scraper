// What to say when a run stops: a heading for the step it stopped at, and what
// to try. Nothing is suggested when the message itself already says it.

import { HOSTED } from './hosted.js';

const HEADINGS = {
  fetch: "The page didn't load.",
  distill: "The page's text couldn't be read.",
  infer: "The records couldn't be extracted.",
  validate: 'No usable records came back.',
};

const aboutSavedSelectors = (message) => /saved selectors/i.test(message);
const noAnswer = (message) => /failed to fetch|networkerror|load failed|lost connection/i.test(message);
const badCertificate = (message) => /security certificate of/i.test(message);
const oldBackend = (message) => /running older code/i.test(message);

export function errorHeading({ step, message }) {
  if (aboutSavedSelectors(message)) return "Saved selectors can't read this page.";
  if (noAnswer(message) || oldBackend(message)) return HOSTED ? "The server didn't answer." : "The backend didn't answer.";
  if (badCertificate(message)) return "This site couldn't prove who it is.";
  return HEADINGS[step] || "That didn't work.";
}

export function suggestions({ step, message }) {
  const m = message.toLowerCase();
  if (aboutSavedSelectors(message)) {
    return [
      'Set “How pages are read” to Hybrid and run once with the same fields; that saves the selectors.',
      'Selectors are kept per site and per request, so the address and the fields need to match.',
    ];
  }
  // These messages already say what to do.
  if (oldBackend(message) || badCertificate(message) || /usage limit|out of credit|markpull_ai_|rate limit|too many requests|server is busy/.test(m)) return [];
  if (noAnswer(message)) {
    return [HOSTED
      ? "Couldn't reach the server. Check your connection and try again in a moment."
      : 'Is the backend running? Start it with start.bat, or check the backend URL in Settings.'];
  }
  if (/api key|your key|401|authentication/.test(m)) {
    return [HOSTED ? 'Check your AI service key in Settings.' : 'Check the API key in .env, or paste one in Settings.'];
  }
  const tips = [];
  if (step === 'fetch') {
    tips.push('Open the link in your browser to check it exists.');
    if (!HOSTED) tips.push('Sites that block bots: turn on “show browser window” in advanced.');
  }
  if (step === 'validate' || m.includes('no items')) tips.push('Describe what you want more plainly, or define the fields with types.');
  return tips.length ? tips : ['Temporary errors often go away on a second run.'];
}
