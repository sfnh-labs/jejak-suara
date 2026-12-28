import { useMemo } from "react";
import Stage from "@/app/suara/Panggung";
import { stages } from "./server";

export function Panggung() {
  return <Stage initial={useMemo(stages, [])} />;
}
