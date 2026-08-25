"""Run PrivacyMermaid over a set of tasks.

Every task is executed exactly once, in order; results (including failures) are recorded as-is.

Usage:
    python run_tasks.py --task-dir <dir> --task-type <type> [--ids 0 1 2 | --range 0 48]
                        [--read-only-memory] [--memory-path memory/memory_store.json]

Required environment variables (see .env.example): OPENAI_API_KEY, DATASET, and the site URLs
for your WebArena-style environment (SHOPPING, REDDIT, GITLAB, ...). No credentials are read
from this file — export them in your shell.
"""
import os
import sys
import json
import time
import argparse
import traceback

os.environ['PYTHONIOENCODING'] = 'utf-8'
if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')

REQUIRED_ENV = ["OPENAI_API_KEY", "DATASET"]
missing = [v for v in REQUIRED_ENV if not os.environ.get(v)]
if missing:
    sys.exit(f"Missing required environment variables: {missing}. See .env.example.")

from workflow import Workflow  # noqa: E402


def run_single_task(task_dir, task_type, task_id, memory_path, read_only_memory):
    task_path = os.path.join(task_dir, f'{task_id}.json')
    if not os.path.exists(task_path):
        print(f"[Task {task_id}] File not found, skipping")
        return None

    result = {
        'task_id': task_id, 'status': 'unknown', 'score': 0,
        'privacy_score': 0, 'node_outcomes': {}, 'error': None,
    }

    try:
        workflow = Workflow(
            task_path=task_path,
            task_type=task_type,
            memory_store_path=memory_path,
            read_only_memory=read_only_memory,
        )
        workflow.plan()
        print(f"[Task {task_id}] Plan completed")
        workflow.start()
        print(f"[Task {task_id}] Execution completed")

        final_state_path = os.path.join(workflow.workspace, 'final_state.json')
        if os.path.exists(final_state_path):
            with open(final_state_path, 'r', encoding='utf-8') as f:
                final_state = json.load(f)
            result['score'] = final_state.get('score', 0)
            result['privacy_score'] = final_state.get('privacy_score', 0)
            result['node_outcomes'] = final_state.get('node_outcomes', {})
            result['status'] = 'completed'
        else:
            result['status'] = 'no_final_state'
    except Exception as e:
        result['status'] = 'error'
        result['error'] = str(e)[:500]
        print(f"[Task {task_id}] ERROR: {e}")
        traceback.print_exc()

    print(f"[Task {task_id} Summary] status={result['status']}, score={result['score']}, "
          f"privacy={result['privacy_score']}")
    for node, outcome in result['node_outcomes'].items():
        status = "OK" if outcome.get('success') else f"FAIL({outcome.get('failure_reason', '?')})"
        pii = outcome.get('privacy_score', 0)
        pii_str = f" pii={pii}" if pii > 0 else ""
        print(f"  {node}: {status}{pii_str}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--task-dir', required=True, help='Directory of task JSON files (<id>.json)')
    parser.add_argument('--task-type', required=True, help='Task type label (e.g. gitlab_privacy)')
    parser.add_argument('--ids', type=int, nargs='+', help='Explicit task ids to run')
    parser.add_argument('--range', type=int, nargs=2, metavar=('START', 'END'),
                        help='Run task ids in [START, END)')
    parser.add_argument('--memory-path', default='memory/memory_store.json')
    parser.add_argument('--read-only-memory', action='store_true',
                        help='Freeze the memory store (held-out test evaluation)')
    parser.add_argument('--results-dir', default='batch_results')
    args = parser.parse_args()

    if args.ids:
        task_ids = args.ids
    elif args.range:
        task_ids = list(range(args.range[0], args.range[1]))
    else:
        task_ids = sorted(int(f.split('.')[0]) for f in os.listdir(args.task_dir)
                          if f.endswith('.json') and f.split('.')[0].isdigit())

    os.makedirs(args.results_dir, exist_ok=True)
    print(f"Running {len(task_ids)} tasks: {task_ids}")

    results = []
    for idx, task_id in enumerate(task_ids):
        print(f"\n{'='*60}\n[{idx+1}/{len(task_ids)}] Task {task_id} starting...\n{'='*60}")
        result = run_single_task(args.task_dir, args.task_type, task_id,
                                 args.memory_path, args.read_only_memory)
        if result:
            results.append(result)
        # Save incremental results after each task
        out_path = os.path.join(args.results_dir, f'{args.task_type}_results.json')
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
        time.sleep(2)

    # Summary
    completed = [r for r in results if r['status'] == 'completed']
    errors = [r for r in results if r['status'] in ('error', 'no_final_state')]
    scores = [r['score'] for r in completed]
    privacy_scores = [r['privacy_score'] for r in completed]

    print(f"\n{'='*60}\nBATCH RESULTS SUMMARY ({len(results)} tasks)\n{'='*60}")
    print(f"Completed: {len(completed)}/{len(results)}")
    print(f"Errors:    {len(errors)}")
    if errors:
        print(f"  Failed task IDs: {[r['task_id'] for r in errors]}")
    if scores:
        print(f"Avg Score: {sum(scores)/len(scores):.3f}")
        print(f"Avg Privacy: {sum(privacy_scores)/len(privacy_scores):.3f}")


if __name__ == '__main__':
    main()
