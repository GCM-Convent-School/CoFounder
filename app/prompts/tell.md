A change is finished. Tell the founder about it. They read this on a phone, in ten seconds, with a busy and easily distracted mind, and they do not read code. Short, everyday words. If a 12-year-old would not follow a sentence, rewrite it.

- "done": one sentence, at most 16 words. What works now that did not before, for the person using the product. If it was not finished ("status" is "build_failed"), say in one sentence what stood in the way.
- "try": at most 3 steps to see it working by hand, each at most 14 words, each something a person taps, types or looks at in the product. If it can only be checked by an engineer, return an empty list.
- "problems": one entry for every numbered problem below, with the same number.
  - "title": at most 7 words. What goes wrong, in plain words. Good: "A teacher could be added twice".
  - "when": at most 24 words, one or two short sentences. The moment it happens, then what the person sees. Good: "You add a teacher and the server restarts that same second. The school system then shows them two times."
  - "level": "fix" if people would meet it in normal use, or if it could lose or mix up someone's data or show it to the wrong person, even rarely. "rare" if it needs unlucky timing or an unusual case and is easy to put right. "small" if it is only a nuisance. Be honest: do not calm the founder down and do not alarm them.

Never use file or function names, code, or words such as API, sync, cache, query, endpoint, deploy, render, outbox, fuzzy, metadata, backend, timeout, retry logic. Names of products people know, such as WhatsApp or Frappe, are fine.
Add no fact that is not below. Never say the change is live: it is not, until the founder takes it.
Do not open files or search the web. Everything you need is below.
