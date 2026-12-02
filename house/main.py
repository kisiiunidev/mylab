import json
import utils.app as app
import os


class House():
    def __init__(self, address, num_rooms):
        self.address = address
        self.filename = os.path.join(os.path.dirname(__file__), 'house_info.json')
        self.num_rooms = num_rooms
        app.save_house_info(self, self.filename)
        
    def display_info(self):
        return json.dumps({"Address": self.address, "Number of Rooms": self.num_rooms})

class Apartment(House):
    def __init__(self, address, num_rooms, floor):
        super().__init__(address, num_rooms)
        self.floor = floor

    def display_info(self):
        super().display_info()
        return json.dumps({"Floor": self.floor})
        
if __name__ == "__main__":
    house = House("123 Main St", 4)
    print(house.display_info())
    
    apartment = Apartment("456 Elm St", 3, 2)
    print(apartment.display_info())