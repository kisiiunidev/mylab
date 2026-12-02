def save_house_info(house, filename):
    with open(filename, 'w') as file:
        file.write(house.display_info())
        
        