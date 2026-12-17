import React from "react";

type Variant = "primary" | "secondary" | "on-dark";

export interface PillButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: "md" | "sm";
}

export function PillButton({
  variant = "primary",
  size = "md",
  className = "",
  type = "button",
  ...rest
}: PillButtonProps) {
  const classes = [
    "pill-btn",
    `pill-btn--${variant}`,
    size === "sm" ? "pill-btn--sm" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return <button type={type} className={classes} {...rest} />;
}
