import time
import re


i = 1

listed_states = [
                 "preparing... [ 20% ]", 
                 "caching...[ 40% ]", 
                 "backing up...[ 60% ]", 
                 "finishing...[ 80% ]", 
                 "returning to main thread...[ 100% ]"
               ]


while i < 5:
    print(listed_states[i])
    i += 1
    time.sleep(1)


pattern = r"^(?=.*\d)(?=.*[A-Z])(?=.*[a-z])(?=.*[^\w\d\s:])\S{8,16}$"

password = "mypassword1!"
is_valid = bool(re.fullmatch(pattern, password))
print(is_valid)
