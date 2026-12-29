import type { ComponentProps } from 'react';

const LOOKS = {
  solid: 'font-display bg-ink text-page px-[18px] pt-[11px] pb-3 text-[26px] font-bold',
  quiet: 'bg-chip text-chip-ink px-[18px] text-base',
} as const;

type ButtonProps = Omit<ComponentProps<'button'>, 'disabled'> & {
  look?: keyof typeof LOOKS;
  isBusy?: boolean;
};

export const Button = ({ look = 'solid', isBusy = false, type = 'button', className = '', ...rest }: ButtonProps) => (
  <button
    type={type}
    aria-disabled={isBusy}
    className={`min-h-11 rounded-[3px] leading-none aria-disabled:cursor-progress aria-disabled:opacity-60 ${LOOKS[look]} ${className}`}
    {...rest}
  />
);
