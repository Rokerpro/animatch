import { useId } from "react";
import type { ListService } from "../api/types";
import { serviceNames, type useListService } from "../api/useListService";
import "../styles/new.css";

const services: ListService[] = ["mal", "anilist"];

export function ServiceChoice({
  legend,
  service,
  setService,
  malEnabled,
}: { legend: string } & ReturnType<typeof useListService>) {
  const name = useId();
  if (!malEnabled) return null;
  return (
    <fieldset className="new-question service-choice">
      <legend>{legend}</legend>
      <div className="new-options">
        {services.map((value) => (
          <label className="new-option" key={value}>
            <input
              checked={service === value}
              name={name}
              onChange={() => setService(value)}
              type="radio"
            />
            <span>{serviceNames[value]}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
