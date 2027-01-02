import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { PosterImage } from "../src/components/PosterImage";

const cover = (size: string) => `https://s4.anilist.co/cover/${size}/bx1.png`;
const image = () => screen.getByRole("img", { name: "Cover" });

it("loads the small cover, then the large one, then the placeholder", () => {
  render(<PosterImage alt="Cover" src={cover("large")} />);
  expect(image()).toHaveAttribute("src", cover("medium"));
  fireEvent.error(image());
  expect(image()).toHaveAttribute("src", cover("large"));
  fireEvent.error(image());
  expect(screen.getByText("Image failed to load")).toBeInTheDocument();
});

it("keeps the full-size cover where it is the focus", () => {
  render(<PosterImage alt="Cover" large src={cover("large")} />);
  expect(image()).toHaveAttribute("src", cover("large"));
});
