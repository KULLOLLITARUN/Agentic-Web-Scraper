import { HOSTED } from './hosted.js';

const ALL = [
  {
    name: 'Books',
    url: 'https://books.toscrape.com',
    what: 'every book with its title, price, star rating and stock',
    schema: 'Each book: title (string), price (float, no currency symbol), rating (string), in_stock (boolean)',
  },
  {
    name: 'Quotes',
    url: 'https://quotes.toscrape.com',
    what: 'each quote with its text, author and tags',
    schema: 'Each quote: text (string), author (string), tags (list of strings)',
  },
  {
    name: 'Hacker News',
    url: 'https://news.ycombinator.com',
    what: 'every story with its rank, title, link, points and comment count',
    schema: 'Each story: rank (int), title (string), url (string), points (int or null), comments_count (int or null)',
  },
  {
    name: 'Naukri jobs',
    url: 'https://www.naukri.com/ai-ml-engineer-jobs-in-bangalore?k=ai%20ml%20engineer&l=bangalore&nignbevent_src=jobsearchDeskGNB',
    what: 'every job with title, company, experience, salary, location and skills',
    schema: 'Each job: title (string), company (string), experience (string), salary (string), location (string), skills (list of strings)',
    blocksBots: true,
  },
];

// A hosted site does not push a site that is known to turn bots away.
export const PRESETS = HOSTED ? ALL.filter((p) => !p.blocksBots) : ALL;
