import { render, screen } from "@testing-library/react";
import { ErrorBoundary } from "../components/ErrorBoundary";

function Boom({ message }: { message: string }): JSX.Element {
  throw new Error(message);
}

describe("ErrorBoundary", () => {
  beforeEach(() => vi.spyOn(console, "error").mockImplementation(() => undefined));

  it("shows a recoverable message instead of a blank screen", () => {
    render(<ErrorBoundary><Boom message="kaboom" /></ErrorBoundary>);
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong on this screen");
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
  });

  it("explains a stale deployment when a code chunk fails to load", () => {
    render(<ErrorBoundary><Boom message="Failed to fetch dynamically imported module: /assets/Fleet-x.js" /></ErrorBoundary>);
    expect(screen.getByRole("alert")).toHaveTextContent("RoadOS was updated");
  });

  it("renders children when nothing throws", () => {
    render(<ErrorBoundary><p>fine</p></ErrorBoundary>);
    expect(screen.getByText("fine")).toBeInTheDocument();
  });
});
