import { loginError } from '../lib/login-errors';
import { TimezoneField } from './timezone-field';

type SignInFormProps = {
  query: string | undefined;
  invite?: string;
};

export const SignInForm = ({ query, invite }: SignInFormProps) => {
  const error = loginError(query);

  return (
    <form method="post" action="/api/auth/google/login">
      {error ? (
        <p role="alert" className="mb-6 max-w-[60ch] text-lg">
          {error}
        </p>
      ) : null}
      {invite ? <input type="hidden" name="invite" value={invite} /> : null}
      <TimezoneField />
      <button
        type="submit"
        className="font-display text-cover rounded-[3px] bg-black px-6 pt-3.5 pb-4 text-[28px] leading-none font-bold"
      >
        Войти через Google
      </button>
    </form>
  );
};
