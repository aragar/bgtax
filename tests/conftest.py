from hypothesis import settings

# quick: the same returns each time (derandomize), so that a push doesn't fail by chance. deadline=None: no time limit for one
# return, because a busy computer is slow. database=None: no files of its own in the folder.
settings.register_profile("quick", max_examples=200, derandomize=True, deadline=None, database=None)
settings.register_profile("long", max_examples=5000, deadline=None, database=None)
settings.load_profile("quick")
