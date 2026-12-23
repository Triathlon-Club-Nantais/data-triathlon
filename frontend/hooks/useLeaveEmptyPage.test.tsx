import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useLeaveEmptyPage } from "./useLeaveEmptyPage";

type List = Parameters<typeof useLeaveEmptyPage>[1];
type Count = Parameters<typeof useLeaveEmptyPage>[2];

function leave(page: number, list: object, count: object) {
  const goTo = vi.fn();
  const settled = { data: [], isFetching: false, isPlaceholderData: false, error: null };
  const { result } = renderHook(() =>
    useLeaveEmptyPage(page, { ...settled, ...list } as unknown as List, { ...settled, ...count } as unknown as Count, goTo),
  );
  return { goTo, waiting: result.current };
}

describe("useLeaveEmptyPage (#1974)", () => {
  it("goes to the last page that exists", () => {
    const { goTo, waiting } = leave(9, {}, { data: { total: 45 } });
    expect(goTo).toHaveBeenCalledExactlyOnceWith(3);
    expect(waiting).toBe(true);
  });

  it("never stays on the same page because of a stale total", () => {
    expect(leave(3, {}, { data: { total: 60 } }).goTo).toHaveBeenCalledExactlyOnceWith(2);
  });

  it("does not jump on the rows of the previous page while a retry is paused", () => {
    const { goTo, waiting } = leave(3, { isPlaceholderData: true }, { data: { total: 60 } });
    expect(goTo).not.toHaveBeenCalled();
    expect(waiting).toBe(true);
  });

  it("gives way to the error of the list", () => {
    const { goTo, waiting } = leave(3, { error: new Error("panne") }, { data: { total: 60 } });
    expect(goTo).not.toHaveBeenCalled();
    expect(waiting).toBe(false);
  });

  it("lets a first page that is really empty say so", () => {
    const { goTo, waiting } = leave(1, {}, { data: { total: 0 } });
    expect(goTo).not.toHaveBeenCalled();
    expect(waiting).toBe(false);
  });
});
