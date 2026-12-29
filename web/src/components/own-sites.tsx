import type { Edition, Story } from '../lib/api';
import { ShowMore } from './show-more';
import { StoryItem } from './story-item';

const VISIBLE = 3;

const items = (stories: Story[]) => stories.map((story) => <StoryItem key={story.id} story={story} look="own" />);

export const OwnSites = ({ sites }: { sites: Edition['sites'] }) => (
  <section className="pt-[clamp(88px,11vw,168px)]">
    <h2 className="font-display text-lead font-extrabold">Мои источники</h2>
    {sites.map(({ site, stories }) => (
      <section key={site} className="grid-12 mt-[clamp(40px,5vw,72px)] max-[760px]:block">
        <h3 className="font-display text-site sticky top-6 col-span-5 self-start font-bold wrap-break-word max-[760px]:static max-[760px]:mb-4">
          {site}
        </h3>
        <div className="col-start-6 -col-end-1">
          <div className="space-y-[22px]">{items(stories.slice(0, VISIBLE))}</div>
          {stories.length > VISIBLE ? (
            <ShowMore count={stories.length - VISIBLE}>{items(stories.slice(VISIBLE))}</ShowMore>
          ) : null}
        </div>
      </section>
    ))}
  </section>
);
