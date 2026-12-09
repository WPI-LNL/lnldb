"""
The build the site is running, for the page footer, for asset URLs and for error reports.

Read straight from the ``.git`` folder, so it works where the ``git`` program is not installed.
"""
import os


def git_sha(path):
    """
    The commit checked out in the repository at ``path``, or None if that cannot be worked out.

    Copes with a detached HEAD, with refs that have been packed, and with a worktree (where
    ``.git`` is a file naming the real folder).
    """
    try:
        git_dir = os.path.join(path, '.git')
        if os.path.isfile(git_dir):
            # A worktree or submodule: ".git" holds "gitdir: <path>".
            with open(git_dir) as handle:
                pointer = handle.read().strip()
            if not pointer.startswith('gitdir:'):
                return None
            git_dir = os.path.normpath(os.path.join(path, pointer[len('gitdir:'):].strip()))

        with open(os.path.join(git_dir, 'HEAD')) as handle:
            head = handle.read().strip()
        if not head.startswith('ref:'):
            return head or None  # detached: HEAD holds the commit itself
        ref = head[len('ref:'):].strip()

        # A worktree keeps its branches in the main repository's folder.
        common_dir = git_dir
        common_file = os.path.join(git_dir, 'commondir')
        if os.path.isfile(common_file):
            with open(common_file) as handle:
                common_dir = os.path.normpath(os.path.join(git_dir, handle.read().strip()))

        ref_file = os.path.join(common_dir, *ref.split('/'))
        if os.path.isfile(ref_file):
            with open(ref_file) as handle:
                return handle.read().strip() or None

        packed = os.path.join(common_dir, 'packed-refs')
        if os.path.isfile(packed):
            with open(packed) as handle:
                for line in handle:
                    sha, _, name = line.strip().partition(' ')
                    if name == ref:
                        return sha
    except (OSError, UnicodeDecodeError):
        pass
    return None
