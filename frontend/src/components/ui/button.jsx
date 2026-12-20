import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva } from "class-variance-authority"
import { cn } from "@/lib/utils"

// BoardUI-style button: 10px radius, soft shadow, blue gradient primary,
// white/slate secondary surfaces. Adapted manually (BoardUI targets
// Tailwind v4; HeDesk is Tailwind 3.4) — see frontend/BOARDUI.md.
const buttonVariants = cva(
  [
    "inline-flex items-center justify-center gap-2 whitespace-nowrap",
    "rounded-[10px] text-sm font-medium tracking-[-0.01em]",
    "transition-colors duration-150",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/30 focus-visible:ring-offset-1",
    "disabled:pointer-events-none disabled:opacity-50",
    "active:scale-[0.99]",
    "[&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0",
  ].join(" "),
  {
    variants: {
      variant: {
        default:
          "text-white bg-gradient-to-b from-blue-500 to-blue-600 shadow-[inset_0_1px_0_rgb(255_255_255/0.25),0_1px_2px_0_rgb(15_23_42/0.10)] hover:from-blue-500 hover:to-blue-700",
        destructive:
          "text-white bg-gradient-to-b from-red-500 to-red-600 shadow-[inset_0_1px_0_rgb(255_255_255/0.25),0_1px_2px_0_rgb(15_23_42/0.10)] hover:to-red-700",
        outline:
          "text-slate-700 border border-slate-200 bg-white shadow-card hover:bg-slate-50 hover:text-slate-900",
        secondary:
          "text-slate-800 border border-slate-200/70 bg-slate-100 shadow-card hover:bg-slate-200/70",
        ghost: "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
        link: "text-blue-600 underline-offset-4 hover:underline",
      },
      size: {
        default: "h-10 px-4",
        sm: "h-9 rounded-lg px-3.5 text-[13px]",
        lg: "h-11 px-6",
        icon: "h-10 w-10",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  }
)

const Button = React.forwardRef(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button"
    return (
      <Comp
        ref={ref}
        className={cn(buttonVariants({ variant, size, className }))}
        {...props}
      />
    )
  }
)
Button.displayName = "Button"

export { Button, buttonVariants }
