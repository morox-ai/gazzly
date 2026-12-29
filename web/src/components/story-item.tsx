import type { Story } from '../lib/api';
import { bindShortWords, plural } from '../lib/text';
import { SourceLink } from './source-link';
import { StoryActions } from './story-actions';

const LONG_LEAD = 150;

const STYLES = {
  lead: { text: 'font-display text-lead font-extrabold text-balance', actions: 'mt-[clamp(20px,2.6vw,40px)]' },
  longLead: {
    text: 'font-display text-lead-long font-extrabold text-balance',
    actions: 'mt-[clamp(20px,2.6vw,40px)]',
  },
  large: { text: 'font-display text-large font-bold text-balance', actions: 'mt-3' },
  text: { text: 'text-story text-pretty', actions: 'mt-1.5' },
  own: { text: 'text-small text-pretty', actions: '' },
} as const;

type StoryItemProps = {
  story: Story;
  look: 'lead' | 'large' | 'text' | 'own';
  className?: string;
};

export const StoryItem = ({ story, look, className }: StoryItemProps) => {
  const { id, text, language, url, source, other_sources: others, vote, reason } = story;
  const style = STYLES[look === 'lead' && text.length > LONG_LEAD ? 'longLead' : look];

  return (
    <article className={className}>
      <p lang={language} className={`wrap-break-word ${style.text}`}>
        {bindShortWords(text)}
      </p>
      <div className={style.actions}>
        <StoryActions id={id} initial={{ vote, reason }}>
          <span className="text-soft text-sm leading-tight">
            <SourceLink id={id} url={url}>
              {look === 'own' ? 'Оригинал' : source}
            </SourceLink>
            {others > 0 ? ` и ещё ${others} ${plural(others, 'издание', 'издания', 'изданий')}` : null}
          </span>
        </StoryActions>
      </div>
    </article>
  );
};
