import { describe, expect, it } from "vitest";

import { SseParser, trimUrl } from "./api";

describe("SseParser", () => {
  it("keeps an event split over two chunks until it's complete", () => {
    const parser = new SseParser();
    expect(parser.push('event: verdict\ndata: {"a"')).toEqual([]);
    expect(parser.push(":1}\n\n: ping\n\nevent: done\r\ndata: {}\r\n\r\n")).toEqual([
      { event: "verdict", data: '{"a":1}' },
      { event: "done", data: "{}" },
    ]);
  });
});

describe("trimUrl", () => {
  it("drops trailing slashes and spaces", () => {
    expect(trimUrl(" http://localhost:8000// ")).toBe("http://localhost:8000");
  });
});
