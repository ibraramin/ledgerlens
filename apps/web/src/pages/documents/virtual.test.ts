import { describe, expect, it } from "vitest";
import {
  computeVirtualWindow,
  DEFAULT_OVERSCAN,
  VIRTUALIZE_AFTER,
  VIRTUAL_ROW_HEIGHT,
} from "./virtual";

describe("computeVirtualWindow", () => {
  it("returns an empty window for zero/negative counts", () => {
    expect(
      computeVirtualWindow({ count: 0, rowHeight: 56, viewportHeight: 480, scrollTop: 0 }),
    ).toEqual({ start: 0, end: 0, paddingTop: 0, paddingBottom: 0, totalHeight: 0, visibleCount: 0 });
    expect(
      computeVirtualWindow({ count: -4, rowHeight: 56, viewportHeight: 480, scrollTop: 0 }).end,
    ).toBe(0);
  });

  it("covers the viewport plus overscan from the top", () => {
    const win = computeVirtualWindow({
      count: 100,
      rowHeight: 50,
      viewportHeight: 250,
      scrollTop: 0,
    });
    expect(win.visibleCount).toBe(5);
    expect(win.start).toBe(0);
    expect(win.end).toBe(5 + DEFAULT_OVERSCAN);
    expect(win.paddingTop).toBe(0);
    expect(win.paddingBottom).toBe((100 - win.end) * 50);
    expect(win.totalHeight).toBe(5000);
  });

  it("shifts the window with scrollTop and keeps overscan on both sides", () => {
    const win = computeVirtualWindow({
      count: 100,
      rowHeight: 50,
      viewportHeight: 250,
      scrollTop: 1000, // rows 20..24 visible
      overscan: 2,
    });
    expect(win.start).toBe(18);
    expect(win.end).toBe(27);
    expect(win.paddingTop).toBe(18 * 50);
    expect(win.paddingBottom).toBe((100 - 27) * 50);
  });

  it("clamps at the bottom of the list", () => {
    const win = computeVirtualWindow({
      count: 40,
      rowHeight: 56,
      viewportHeight: 560,
      scrollTop: 10_000,
      overscan: 3,
    });
    expect(win.start).toBe(39);
    expect(win.end).toBe(40);
    expect(win.paddingBottom).toBe(0);
    expect(win.paddingTop).toBe(39 * 56);
  });

  it("covers the full list when the viewport is taller than the content", () => {
    const win = computeVirtualWindow({
      count: 10,
      rowHeight: 56,
      viewportHeight: 2000,
      scrollTop: 0,
      overscan: 3,
    });
    expect(win.start).toBe(0);
    expect(win.end).toBe(10);
    expect(win.paddingTop).toBe(0);
    expect(win.paddingBottom).toBe(0);
  });

  it("tolerates a zero viewport, negative scroll and bad inputs", () => {
    const zeroViewport = computeVirtualWindow({
      count: 5,
      rowHeight: 40,
      viewportHeight: 0,
      scrollTop: -20,
      overscan: 0,
    });
    expect(zeroViewport.visibleCount).toBe(1);
    expect(zeroViewport.start).toBe(0);
    expect(zeroViewport.end).toBe(1);

    const badRowHeight = computeVirtualWindow({
      count: 3,
      rowHeight: 0,
      viewportHeight: 10,
      scrollTop: Number.NaN,
      overscan: Number.NaN,
    });
    expect(badRowHeight.totalHeight).toBe(3);
    expect(badRowHeight.start).toBe(0);
  });

  it("exports constants that match the table styling", () => {
    expect(VIRTUALIZE_AFTER).toBe(30);
    expect(VIRTUAL_ROW_HEIGHT).toBe(56);
    expect(DEFAULT_OVERSCAN).toBe(3);
  });
});
