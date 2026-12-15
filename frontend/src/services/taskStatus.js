// Keep only visible progress and counts, never planner internals or error traces.
export function taskProgress(previous, message, { completed, total, goalId } = {}) {
  const text = typeof message === 'string' ? message.replace(/\s+/g, ' ').trim() : '';
  const label = text && !/^[A-Z_]+$/.test(text) ? text.slice(0, 240) : '';
  const hasCounts = Number.isSafeInteger(total) && total > 0 &&
    Number.isSafeInteger(completed) && completed >= 0 && completed <= total;
  if (!label && !hasCounts) return previous;
  const sameGoal = goalId === previous?.goalId;
  return {
    label: label || (sameGoal && previous?.label) || 'Working',
    goalId,
    counts: hasCounts ? { completed, total } : sameGoal ? previous?.counts : null,
  };
}

const states = {
  COMPLETED: 'Completed', SUCCESS: 'Completed', NEEDS_USER: 'Needs your input',
  FAILED: 'Failed', INCOMPLETE: 'Incomplete', CANCELLED: 'Cancelled', PAUSED: 'Paused',
};

export function taskOutcome({ success, status, goals = [] }) {
  const items = goals.filter(g => typeof g?.goal === 'string').map(g => ({
    title: g.goal.slice(0, 240),
    label: Object.hasOwn(states, g.state) ? states[g.state] : 'Unverified',
  }));
  const incomplete = success === false || items.some(g => g.label !== 'Completed');
  let label = Object.hasOwn(states, status) ? states[status] : null;
  if (incomplete && (!label || label === 'Completed')) label = 'Incomplete';
  if (!items.length && (!label || label === 'Completed')) return null;
  return { label: label || 'Completed', items };
}
