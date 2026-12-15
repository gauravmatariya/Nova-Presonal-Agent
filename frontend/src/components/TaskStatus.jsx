import { useEffect, useState } from 'react';

function Elapsed({ start }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setSeconds(Math.floor((performance.now() - start) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [start]);
  return seconds > 0 && <span aria-hidden="true">{seconds}s</span>;
}

export function TaskActivity({ turn }) {
  const { progress, text, start } = turn;
  const counts = progress?.counts;
  const label = progress?.label || (text ? 'Responding' : 'Thinking');
  return <div className="nw-activity">
    <div className="nw-pulse" aria-hidden="true"><i/><i/><i/><i/><i/></div>
    <div className="nw-phase" role="status" aria-atomic="true">
      <span title={label}>{label}</span>
      {counts && <b>{counts.completed} / {counts.total}</b>}
    </div>
    <Elapsed start={start}/>
    {counts && <progress aria-label="Task progress" max={counts.total} value={counts.completed}/>}
  </div>;
}

export function TaskOutcome({ outcome }) {
  if (!outcome) return null;
  const { label, items } = outcome;
  if (!items?.length) return <strong className="nw-result">{label}</strong>;
  const done = items.filter(item => item.label === 'Completed').length;
  return <details className="nw-results" open={label !== 'Completed'}>
    <summary data-ok={label === 'Completed'}>{label} · {done} of {items.length} tasks complete</summary>
    {items.map((item, index) => <div key={index}>
      <span>{item.title}</span><b data-ok={item.label === 'Completed'}>{item.label}</b>
    </div>)}
  </details>;
}
