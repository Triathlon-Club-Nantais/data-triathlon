"use client";
import { Button } from "@/components/tcn";

export function PrintButton() {
  return (
    <Button variant="secondary" size="sm" onClick={() => window.print()}>
      Imprimer
    </Button>
  );
}
