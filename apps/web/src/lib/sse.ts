/**
 * A small Server-Sent Events parser for fetch() streams.
 *
 * Why not the browser's EventSource? It reconnects by itself when the stream
 * ends, which here would start a new (paid) search. fetch() + this parser
 * gives full control: one request, cancelled with an AbortController.
 *
 * The wire format: events are separated by a blank line; each line is
 * "field: value" ("event", "data", "id", "retry"); lines starting with ":"
 * are comments (keep-alive pings). A network chunk can end anywhere, even
 * mid-line, so unfinished text is kept until the next chunk arrives.
 */

export interface SseMessage {
  event: string; // "message" when the server sent no event name
  data: string;
}

export class SseParser {
  private buffer = "";

  /** Feed a decoded chunk; returns the messages it completed. */
  push(chunk: string): SseMessage[] {
    this.buffer += chunk.replace(/\r\n?/g, "\n");
    const messages: SseMessage[] = [];
    let end: number;
    while ((end = this.buffer.indexOf("\n\n")) !== -1) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      const message = parseBlock(block);
      if (message) messages.push(message);
    }
    return messages;
  }
}

function parseBlock(block: string): SseMessage | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line === "" || line.startsWith(":")) continue; // comment, e.g. ": ping"
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    // One optional space after the colon belongs to the format, not the value
    const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  return data.length ? { event, data: data.join("\n") } : null;
}

/** The messages of an SSE response body, as they arrive. */
export async function* readSse(body: ReadableStream<BufferSource>): AsyncGenerator<SseMessage> {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  const parser = new SseParser();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    yield* parser.push(value);
  }
}
