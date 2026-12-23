import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { toast } = vi.hoisted(() => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("sonner", () => ({ toast }));

import { AddFromList } from "./AddFromList";

const onAdd = vi.fn();
const show = () =>
  render(
    <AddFromList
      label="Ajouter un jeune"
      placeholder="Choisir un jeune…"
      options={[
        { value: 1, label: "Alix" },
        { value: 2, label: "Lou" },
      ]}
      success="Jeune ajouté."
      onAdd={onAdd}
    />,
  );

describe("AddFromList (#1922)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    onAdd.mockResolvedValue(undefined);
  });

  it("writes nothing while values are browsed, then once from the button, by keyboard", async () => {
    show();
    const list = screen.getByLabelText("Ajouter un jeune");
    await userEvent.tab();
    expect(list).toHaveFocus();
    await userEvent.selectOptions(list, "1");
    await userEvent.selectOptions(list, "2");
    expect(onAdd).not.toHaveBeenCalled();

    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Ajouter" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Jeune ajouté."));
    expect(onAdd.mock.calls).toEqual([[2]]);
    expect(list).toHaveValue("");
    expect(screen.getByRole("button", { name: "Ajouter" })).toHaveFocus();
  });

  it("does nothing without a choice", async () => {
    show();
    await userEvent.click(screen.getByRole("button", { name: "Ajouter" }));
    expect(onAdd).not.toHaveBeenCalled();
  });

  it("keeps the focus on the button once nothing is left to add", async () => {
    const list = (options: { value: number; label: string }[]) => (
      <AddFromList label="Ajouter un jeune" placeholder="Choisir…" options={options} success="Ajouté." onAdd={onAdd} />
    );
    const { rerender } = render(list([{ value: 1, label: "Alix" }]));
    const button = screen.getByRole("button", { name: "Ajouter" });
    button.focus();
    rerender(list([]));
    expect(button).toHaveFocus();
    expect(button).toHaveAttribute("aria-disabled", "true");
    await userEvent.keyboard("{Enter}");
    expect(onAdd).not.toHaveBeenCalled();
  });

  it("sends a single request while one is pending", async () => {
    onAdd.mockReturnValue(new Promise(() => {}));
    show();
    await userEvent.selectOptions(screen.getByLabelText("Ajouter un jeune"), "1");
    await userEvent.dblClick(screen.getByRole("button", { name: "Ajouter" }));
    expect(onAdd).toHaveBeenCalledTimes(1);
  });

  it("keeps a choice made while the previous one is being sent", async () => {
    let finish = () => {};
    onAdd.mockReturnValue(new Promise<void>((resolve) => (finish = resolve)));
    show();
    const list = screen.getByLabelText("Ajouter un jeune");
    await userEvent.selectOptions(list, "1");
    await userEvent.click(screen.getByRole("button", { name: "Ajouter" }));
    await userEvent.selectOptions(list, "2");
    finish();
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(list).toHaveValue("2");
  });

  it("keeps the choice when the request fails", async () => {
    onAdd.mockRejectedValue(new Error("Refusé."));
    show();
    await userEvent.selectOptions(screen.getByLabelText("Ajouter un jeune"), "1");
    await userEvent.click(screen.getByRole("button", { name: "Ajouter" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Refusé."));
    expect(screen.getByLabelText("Ajouter un jeune")).toHaveValue("1");
  });
});
