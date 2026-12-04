# The security checks AsChecked makes

Back to the [README](../README.md).

AsChecked is not a security scan, and it never says a project is safe. It reads your project's files and lists the
problems it found in what it checked. The checks on this page tell it where to look on two kinds of project: an app with
its own server, and a product with its own AI features. They sit beside its other checks (who can see or change what,
keys left in files, Supabase, Firebase, Electron and CI rules) and do not replace them.

## Server routes and APIs

Used only when your project has its own server endpoints: API routes, server actions, cloud functions or a backend.

- **Whose record:** whether the server checks, on every request that reads, changes or deletes a record, that the person asking owns it or has the right role. Why it matters: without it, anyone can change a number in an address and see or erase other people's data.
- **Fields that give power or set money:** whether the server refuses a role, owner, plan, price or amount sent by the browser. Why it matters: otherwise a user can make themselves an admin or pay what they like.
- **Admin and internal routes:** whether admin pages check the role on the server, and whether a default admin account was left in. Why it matters: a hidden page can still be reached by anyone who finds its address.
- **Server fetches:** whether the server limits where it may go when it fetches an address a user typed. Why it matters: otherwise a user can make your server read internal systems it can reach.
- **Forged requests:** whether another website can make a signed-in user's browser act for them, counting the protection your framework already gives. Why it matters: a forged request can change settings or spend money without the user knowing.
- **How often:** whether sign-in, sign-up, password reset and anything that costs money or sends messages has a limit. Why it matters: without one, someone can guess passwords or run up your bill.
- **Webhooks:** whether messages from payment and other services are checked for their signature before your app acts. Why it matters: otherwise anyone can tell your app that an order was paid.
- **User text:** whether text a user typed goes into a database query, a command or a page as code. Why it matters: that is how attackers read a database or run code in other users' browsers.
- **Uploads, sessions and errors:** limits on file type and size; how passwords are stored; built-in or default secret keys; sign-ins that never expire; debug mode and error details shown to users. Why it matters: each one gives an attacker an easy way in or a map of your app.

## AI features and agents

Used only when your product itself calls an AI model, beside the checks it already makes on AI keys, spending and
actions that need a person's confirmation.

- **Outside text:** whether text you do not control (user messages, uploads, web pages, emails, other users' content) can steer an AI that has tools, other people's data or secrets. Why it matters: a hidden instruction in a document can make the AI work for someone else.
- **The model's answer:** whether the AI's answer is used in a database query, a command, a page, a link or a file path without a check. Why it matters: an answer can carry the same tricks as text a user typed.
- **System prompt:** whether the instructions given to the AI hold a secret, or are the only thing that stops a user seeing what they should not. Why it matters: users can often get an AI to reveal or ignore its instructions.
- **Tools, connectors and agent settings:** whether each tool the AI can use reaches only what the feature needs. Why it matters: a tool with wider access turns a small mistake into a large one.
- **Shared between users:** whether memory, caches, search indexes or logs can show one user's content to another. Why it matters: that leaks private data without anyone attacking.
- **AI calls:** whether there is a spending limit for each user, and what personal data goes into logs or outside tools. Why it matters: one user can run up a large bill, and logs can leak personal data.

## Where the checks come from

They draw on three public lists from OWASP, a non-profit that publishes the most common security risks:

- [OWASP Top 10:2025](https://top10.owasp.org/2025/), for web applications.
- [OWASP Top 10 for LLM Applications 2026](https://genai.owasp.org/top-10-for-llm-applications-2026/), for apps that use AI models.
- [OWASP Top 10 for Agentic Applications for 2026](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/), for AI that uses tools and acts on its own.

The editions were checked at the OWASP sites on 4 Dec 2026. AsChecked's report uses plain words, not the lists' codes.
