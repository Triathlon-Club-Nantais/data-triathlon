"use client";
import { useId, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";

/**
 * Ajouter un élément choisi dans une liste (#1922). Choisir n'écrit rien : au
 * clavier, une flèche ou une lettre change la valeur d'une liste fermée (WCAG
 * 3.2.2), seul le bouton déclenche le geste.
 *
 * `<select>` natif : clavier et lecteur d'écran compris.
 */
export function AddFromList({
  label,
  hideLabel = false,
  placeholder,
  options,
  action = "Ajouter",
  actionName,
  success,
  onAdd,
}: {
  label: string;
  hideLabel?: boolean;
  placeholder: string;
  options: { value: number; label: string; disabled?: boolean }[];
  action?: string;
  /** Nom accessible du bouton, quand l'écran en aligne plusieurs. */
  actionName?: string;
  success: string | ((value: number) => string);
  onAdd: (value: number) => Promise<unknown>;
}) {
  const id = useId();
  const [choice, setChoice] = useState("");
  const [pending, setPending] = useState(false);
  const empty = options.length === 0;
  // Une option disparue (ajoutée depuis un autre poste) ne reste pas choisie.
  const value = options.some((option) => String(option.value) === choice) ? choice : "";

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    // Jamais `disabled` : le bouton perdrait le focus, y compris après le dernier ajout.
    if (!value || pending) return;
    setPending(true);
    try {
      await onAdd(Number(value));
      // Un choix fait pendant l'envoi reste en place.
      setChoice((current) => (current === value ? "" : current));
      toast.success(typeof success === "function" ? success(Number(value)) : success);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-1.5">
      {!hideLabel && <Label htmlFor={id}>{label}</Label>}
      <div className="flex items-center gap-2">
        <select
          id={id}
          aria-label={hideLabel ? label : undefined}
          required
          className="border-input h-9 min-h-11 min-w-0 flex-1 rounded-md border bg-transparent px-2 text-sm md:min-h-0"
          value={value}
          disabled={empty}
          onChange={(e) => setChoice(e.target.value)}
        >
          <option value="" disabled>
            {placeholder}
          </option>
          {options.map((option) => (
            <option key={option.value} value={option.value} disabled={option.disabled}>
              {option.label}
            </option>
          ))}
        </select>
        <Button
          type="submit"
          variant="outline"
          className="h-9 min-h-11 aria-busy:opacity-50 aria-disabled:opacity-50 md:min-h-0"
          aria-label={actionName}
          aria-busy={pending}
          aria-disabled={empty}
        >
          {action}
        </Button>
      </div>
    </form>
  );
}
