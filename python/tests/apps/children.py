import multiprocessing
import sys


def child(name):
    print("in child", name)


if __name__ == "__main__":
    ctx = multiprocessing.get_context(sys.argv[1])
    print("parent line")
    ps = [ctx.Process(target=child, args=(i,)) for i in range(3)]
    for p in ps:
        p.start()
    for p in ps:
        p.join()
    print("codes", [p.exitcode for p in ps])
