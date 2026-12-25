import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ClubUpcomingRacesCard } from "./ClubUpcomingRacesCard";

describe("ClubUpcomingRacesCard (#1955)", () => {
  it("lists each race with its date and a link to every athlete", () => {
    render(
      <ClubUpcomingRacesCard
        races={[
          {
            race_name: "Triathlon de Nantes",
            race_date: "2027-05-10",
            athletes: [{ id: 3, nom: "INCONNU", prenom: "Zoé" }, { id: 4, nom: "EXEMPLE", prenom: "Alex" }],
          },
        ]}
      />,
    );

    expect(screen.getByRole("heading", { name: "Ils préparent" })).toBeInTheDocument();
    expect(screen.getByText("Triathlon de Nantes")).toBeInTheDocument();
    expect(screen.getByText(/10 mai 2027|10\/05\/2027/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Zoé INCONNU" })).toHaveAttribute("href", "/athletes/3");
    expect(screen.getByRole("link", { name: "Alex EXEMPLE" })).toHaveAttribute("href", "/athletes/4");
  });

  it("renders nothing without any shared race", () => {
    const { container } = render(<ClubUpcomingRacesCard races={[]} />);

    expect(container).toBeEmptyDOMElement();
  });
});
