// The product name, in one place. Markpull = mark (each record on the page)
// + pull (it out as data); the logo puts "Mark" on a highlighter stroke.
export const APP_NAME = { lead: 'Mark', rest: 'pull' };
const BRAND = `${APP_NAME.lead}${APP_NAME.rest}`;
/** The browser tab: what is going on, or what the app is. */
export const pageTitle = (status = '') => (status ? `${status} · ${BRAND}` : `${BRAND} — AI web scraper`);
