import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';

import { lokiResponse } from '../../fixtures';
import { ATTACK } from '../../tests/seed';
import { readMessages, type Message } from '../domain/messages';
import { MessageView } from './StepView';

const { messages } = readMessages([lokiResponse]);
const base = messages.filter((m) => m.kind === 'message')[0];
const message = (rest: Partial<Message>): Message => ({ ...base, omitted: '', missingParts: 0, ...rest });

describe('MessageView', () => {
  it.each(['message', 'system', 'reasoning', 'tool_call', 'tool_result'] as const)(
    'shows HTML and script in a %s as text',
    (kind) => {
      // The second content is JSON, which takes the other way through the component.
      for (const content of [ATTACK, JSON.stringify({ html: ATTACK })]) {
        const { container, unmount } = render(<MessageView message={message({ kind, content })} />);
        expect(container.querySelector('img, script')).toBeNull();
        expect(container).toHaveTextContent('<script>window.__beaconXss=1</script>');
        unmount();
      }
    }
  );

  it('shortens a long message until it is opened', () => {
    render(<MessageView message={message({ content: `${'word '.repeat(2000)}the end` })} />);
    expect(screen.queryByText(/the end/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Show all 10,007 characters' }));
    expect(screen.getByText(/the end/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show less' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('says what is missing', () => {
    render(<MessageView message={message({ content: '', omitted: 'image/png', missingParts: 2 })} />);
    expect(screen.getByText('Not recorded: image/png')).toBeInTheDocument();
    expect(screen.getByText(/Incomplete: 2 of its parts/)).toBeInTheDocument();
  });
});
