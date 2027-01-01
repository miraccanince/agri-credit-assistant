# Web chat

Contract for the browser front end in `ui/`, served by the [chat API](api.md). Plain HTML, CSS and JavaScript: no dependencies, no build step.

| File | Responsibility |
|---|---|
| `chat/chat.js`, `chat/chat.css` | the `<portable-chat>` web component: transcript, input, and the styles of everything inside it |
| `cards.js` | builds an answer from the API's data: opening sentence, cards, steps, suggested questions |
| `source.js` | the side panel: the document behind a source, with the value marked |
| `shell.js`, `shell.css`, `index.html` | the page: API call, conversation list, suggested prompts |

- **An answer starts with a sentence, then the details.** `cards.js` writes the sentence from the API's data with fixed phrases, like the cards; the model writes none of it. The applicant is in the top bar.
- **Cards come from data, not from the answer text.** A finding card pairs each compared value with its source. The text is kept with the saved conversation.
- **KYC cards** show each person with the outcome, the similar list entries and the reason. Their sources are text, not buttons: the register and the list belong to the [KYC service](kyc.md#service).
- **Everything is inserted as text**, never as HTML.
- **Every other source is a button** with a short label ("Animal register, cell B8") that opens the panel, which shows the exact place. A PDF page is an image with a mark over the cell; a sheet or bank loan is a table with the cell marked. On a narrow screen the panel covers the chat. Escape closes it.
- **Status:** under the question, "Thinking" and then the latest finished step. The steps stay folded below the answer.
- **Suggested questions** above the input follow from the latest answer: a filter only for a topic it lists, the bank loans if they are not shown, a review of the applicant. They are sent as typed messages.
- **Conversations** are listed from the browser's `localStorage`, up to 50, and can be reopened. The server keeps its own state only until it stops: after a restart an old conversation is readable, but a follow-up filter needs a new review.
