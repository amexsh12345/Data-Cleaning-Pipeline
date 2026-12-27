def generate_numbers():
    print("开始执行生成器")

    for number in range(3):
        print("准备交出：",number)
        yield number

numbers = generate_numbers()
print("生成器已创建")

print("第一次取值：", next(numbers))

print("开始第一次循环")
for value in numbers:
    print("循环拿到：", value)

print("开始第二次循环")
for value in numbers:
    print("第二次拿到：", value)