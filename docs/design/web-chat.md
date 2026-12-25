# Web chat

Contract for the browser front end in `ui/`, served by the [chat API](api.md). Plain HTML, CSS and JavaScript: no dependencies, no build step.

| File | Responsibility |
|---|---|
| `chat/chat.js`, `chat/chat.css` | the `<portable-chat>` web component: transcript, input, and the styles of everything inside it |
| `cards.js` | builds an answer from the API's data: applicant, summary, cards, steps |
| `source.js` | the side panel: the document behind a source, with the value marked |
| `shell.js`, `shell.css`, `index.html` | the page: API call, conversation list, suggested prompts |

- **Cards come from data, not from the answer text.** A finding card pairs each compared value with its source. The text is kept with the saved conversation.
- **Everything is inserted as text**, never as HTML.
- **Every source is a button** that opens the panel. A PDF page is an image with a mark over the cell; a sheet or bank loan is a table with the cell marked. On a narrow screen the panel covers the chat. Escape closes it.
- **Steps** appear while the turn runs and are then folded above the answer.
- **Conversations** are listed from the browser's `localStorage`, up to 50, and can be reopened. The server keeps its own state only until it stops: after a restart an old conversation is readable, but a follow-up filter needs a new review.
