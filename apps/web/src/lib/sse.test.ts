import { describe, expect, it } from "vitest";

import { SseParser } from "./sse";

describe("SseParser", () => {
  it("parses named events with JSON data", () => {
    const messages = new SseParser().push('event: job\ndata: {"rank": 1}\n\n');
    expect(messages).toEqual([{ event: "job", data: '{"rank": 1}' }]);
  });

  it("keeps an event that's split across network chunks", () => {
    const parser = new SseParser();
    expect(parser.push("event: verd")).toEqual([]);
    expect(parser.push('ict\ndata: {"score":')).toEqual([]);
    expect(parser.push(" 82}\n\nevent: done\n")).toEqual([
      { event: "verdict", data: '{"score": 82}' },
    ]);
    expect(parser.push("data: {}\n\n")).toEqual([{ event: "done", data: "{}" }]);
  });

  it("skips keep-alive comments and handles CRLF line endings", () => {
    const messages = new SseParser().push(": ping\r\n\r\nevent: done\r\ndata: {}\r\n\r\n");
    expect(messages).toEqual([{ event: "done", data: "{}" }]);
  });

  it("joins multi-line data and defaults the event name", () => {
    expect(new SseParser().push("data: a\ndata: b\n\n")).toEqual([
      { event: "message", data: "a\nb" },
    ]);
  });
});
