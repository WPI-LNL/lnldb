"""
The build the site is running, for the page footer, for asset URLs and for error reports.

Read straight from the ``.git`` folder, so it works where the ``git`` program is not installed.
"""
import os


def _read(*path):
    with open(os.path.join(*path)) as handle:
        return handle.read().strip()


def _git_dir(path):
    """The repository's own folder: ``.git``, or for a worktree or submodule the folder its ``.git`` file names
    ("gitdir: <path>"). None when that file says anything else."""
    git_dir = os.path.join(path, '.git')
    if not os.path.isfile(git_dir):
        return git_dir
    pointer = _read(git_dir)
    if not pointer.startswith('gitdir:'):
        return None
    return os.path.normpath(os.path.join(path, pointer[len('gitdir:'):].strip()))


def _branch_sha(git_dir, ref):
    """The commit a branch is at, from its own file or else from the packed refs. None when neither names it."""
    # A worktree keeps its branches in the main repository's folder.
    common_dir = git_dir
    if os.path.isfile(os.path.join(git_dir, 'commondir')):
        common_dir = os.path.normpath(os.path.join(git_dir, _read(git_dir, 'commondir')))

    ref_file = os.path.join(common_dir, *ref.split('/'))
    if os.path.isfile(ref_file):
        return _read(ref_file) or None
    if not os.path.isfile(os.path.join(common_dir, 'packed-refs')):
        return None
    packed = (line.strip().partition(' ') for line in _read(common_dir, 'packed-refs').splitlines())
    return next((sha for sha, _, name in packed if name == ref), None)


def git_sha(path):
    """
    The commit checked out in the repository at ``path``, or None if that cannot be worked out.

    Copes with a detached HEAD, with refs that have been packed, and with a worktree (where
    ``.git`` is a file naming the real folder).
    """
    try:
        git_dir = _git_dir(path)
        if git_dir is None:
            return None
        head = _read(git_dir, 'HEAD')
        if not head.startswith('ref:'):
            return head or None  # detached: HEAD holds the commit itself
        return _branch_sha(git_dir, head[len('ref:'):].strip())
    except (OSError, UnicodeDecodeError):
        return None
